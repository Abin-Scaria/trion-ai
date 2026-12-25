"""Owner-only voice and desktop actions. These routes are absent from the agent tool registry."""
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from backend.desktop_actions import ActionRecord, ActionRequest, Cancellation, Confirmation, Proposal, SessionInput
from backend.desktop_voice import DesktopVoice, Dispatch, EnableVoice, MuteInput, SetSpeech, VoiceStatus
from backend.memory_api import owner


def service(request: Request, response: Response) -> DesktopVoice:
    owner(request, response)
    return request.app.state.desktop


OwnerDesktop = Annotated[DesktopVoice, Depends(service)]


class ArmInput(SessionInput):
    consent: Literal[True]


def router(local_write: Callable[[Request], None]) -> APIRouter:
    api = APIRouter(prefix="/api/v1/desktop", tags=["local-desktop"])

    @api.get("/status")
    async def status(session_id: UUID, desktop: OwnerDesktop) -> VoiceStatus:
        if desktop.providers.probe == "unchecked":
            desktop.refresh()
        return desktop.status(session_id)

    @api.get("/history")
    async def history(desktop: OwnerDesktop) -> list[ActionRecord]:
        return list(reversed(desktop.actions.records))

    @api.post("/refresh")
    async def refresh(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        desktop.refresh()
        return desktop.status(entry.session_id)

    @api.post("/voice/enable")
    async def enable(entry: EnableVoice, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        await desktop.enable(entry)
        return desktop.status(entry.session_id)

    @api.post("/voice/disable")
    async def disable(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        if desktop.session == entry.session_id:
            await desktop.disable()
        return desktop.status(entry.session_id)

    @api.post("/voice/settings")
    async def settings(entry: SetSpeech, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        await desktop.set_speech(entry)
        return desktop.status(entry.session_id)

    @api.post("/voice/mute")
    async def mute(entry: MuteInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        await desktop.mute(entry)
        return desktop.status(entry.session_id)

    @api.post("/voice/capture")
    async def capture(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        await desktop.begin(entry.session_id)
        return desktop.status(entry.session_id)

    @api.post("/voice/stop")
    async def stop(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        await desktop.stop(entry.session_id)
        return desktop.status(entry.session_id)

    @api.post("/voice/dispatch")
    async def dispatch(entry: Dispatch, desktop: OwnerDesktop, request: Request) -> Proposal | None:
        local_write(request)
        return await desktop.dispatch(entry)

    @api.post("/actions/arm")
    async def arm(entry: ArmInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        desktop.actions.arm(entry.session_id)
        return desktop.status(entry.session_id)

    @api.post("/actions/disarm")
    async def disarm(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        if desktop.actions.session == entry.session_id:
            desktop.actions.disarm()
        return desktop.status(entry.session_id)

    @api.post("/lock-session")
    async def revoke(entry: SessionInput, desktop: OwnerDesktop, request: Request) -> VoiceStatus:
        local_write(request)
        if desktop.actions.session == entry.session_id:
            desktop.actions.disarm()
        if desktop.session == entry.session_id:
            await desktop.disable()
        return desktop.status(entry.session_id)

    @api.post("/actions/propose")
    async def propose(entry: ActionRequest, desktop: OwnerDesktop, request: Request) -> Proposal:
        local_write(request)
        return await desktop.actions.propose(entry)

    @api.post("/actions/confirm")
    async def confirm(entry: Confirmation, desktop: OwnerDesktop, request: Request) -> ActionRecord:
        local_write(request)
        return await desktop.actions.confirm(entry)

    @api.post("/actions/cancel")
    async def cancel(entry: Cancellation, desktop: OwnerDesktop, request: Request) -> ActionRecord:
        local_write(request)
        return desktop.actions.cancel(entry)

    return api
