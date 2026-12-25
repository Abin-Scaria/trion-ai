"""Owner-only activity feed, analytics, exports and retention controls."""
from collections.abc import Callable
from datetime import datetime
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.activity_events import PROVIDERS, publish, utc
from backend.activity_store import ActivityStore, Cursor, Filters, csv_export
from backend.memory_api import authorize

NO_STORE = {"Cache-Control": "no-store"}


class Feed(Filters):
    limit: int = Field(default=40, ge=1, le=100)
    cursor_at: AwareDatetime | None = None
    cursor_sequence: Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)] | None = None
    after: Annotated[int, Field(ge=0, le=9_223_372_036_854_775_807)] | None = None

    @model_validator(mode="after")
    def position(self):
        if (self.cursor_at is None) != (self.cursor_sequence is None) or (
                self.after is not None and self.cursor_at is not None):
            raise ValueError("Use exactly one cursor mode.")
        return self


class Export(Filters):
    format: Literal["json", "csv"] = "json"


class Retention(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    days: Annotated[int, Field(ge=1, le=90)]
    confirm: Literal["CHANGE RETENTION"]


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: Literal["DELETE SELECTED", "CLEAR ACTIVITY"]
    ids: Annotated[list[Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]], Field(min_length=1, max_length=100)] | None = None

    @model_validator(mode="after")
    def selection(self):
        if (self.ids is None) != (self.confirm == "CLEAR ACTIVITY"):
            raise ValueError("Match confirmation with the intended selection.")
        return self


def activity_routes(clock: Callable[[], datetime], validate_write: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/activity", tags=["activity"])
    last_rejection = -100.0

    def owner(request: Request, write: bool = False) -> ActivityStore:
        nonlocal last_rejection
        store: ActivityStore = request.app.state.activity
        if not authorize(request):
            now = monotonic()
            if now - last_rejection >= 2:
                last_rejection = now
                publish(store.repository, clock(), "security", "unauthorized_access_rejected", status="blocked")
            raise HTTPException(403, detail={"code": "activity_locked", "message": "Unlock Activity with the local owner key."},
                                headers=NO_STORE)
        if write:
            validate_write(request)
        return store

    @router.get("/events")
    def events(query: Annotated[Feed, Query()], request: Request) -> JSONResponse:
        store = owner(request)
        cursor = Cursor(at=query.cursor_at, sequence=query.cursor_sequence) if query.cursor_at is not None else None
        return JSONResponse(store.list(query, clock(), query.limit, cursor, query.after), headers=NO_STORE)

    @router.get("/analytics")
    def analytics(query: Annotated[Filters, Query()], request: Request) -> JSONResponse:
        store = owner(request)
        now = clock()
        gateway = request.app.state.gateway
        policy = gateway.gateway.store.policy()
        result = store.analytics(query, now)
        with store.repository.connect() as db:
            holds = []
            for row in db.execute("SELECT scope,quota,cooldown_utc FROM vault_holds WHERE scope LIKE 'provider:%'"):
                provider = row["scope"].removeprefix("provider:")
                cooldown = row["cooldown_utc"] if row["cooldown_utc"] and row["cooldown_utc"] > utc(now) else None
                if provider in PROVIDERS and (row["quota"] or cooldown):
                    holds.append({"provider": provider, "quota_reported": bool(row["quota"]), "cooldown_until": cooldown})
        result.update(health=[{"provider": item["provider"], "status": item["status"]}
                              for item in gateway.gateway.provider_status()], holds=holds, running=gateway.running,
                      retention_days=store.retention(), free_only=policy.free_only, limits=[
                          {"provider": target.provider, "paid_opt_in": target.paid_opt_in,
                           "daily_cents": target.day_cents, "monthly_cents": target.month_cents}
                          for target in policy.targets])
        return JSONResponse(result, headers=NO_STORE)

    @router.get("/export")
    def export(query: Annotated[Export, Query()], request: Request) -> Response:
        rows, truncated = owner(request).export(query, clock())
        headers = {**NO_STORE, "Content-Disposition": f'attachment; filename="trion-activity.{query.format}"',
                   "X-TRION-Export-Truncated": "true" if truncated else "false"}
        if query.format == "csv":
            return Response(csv_export(rows), media_type="text/csv", headers=headers)
        return JSONResponse({"events": rows, "truncated": truncated}, headers=headers)

    @router.put("/retention")
    def retention(data: Retention, request: Request) -> JSONResponse:
        store = owner(request, True)
        store.configure(data.days)
        store.sweep(clock())
        return JSONResponse({"retention_days": data.days}, headers=NO_STORE)

    @router.post("/delete")
    def delete(data: Removal, request: Request) -> JSONResponse:
        store = owner(request, True)
        return JSONResponse({"deleted": store.delete(data.ids)}, headers=NO_STORE)

    return router
