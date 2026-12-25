"""Short-lived, read-only screen evidence for one owner-authorized Live session."""
import asyncio
import base64
import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from backend.gateway_models import GatewayError
from backend.live_models import SessionInput
from backend.vision_uia import Window, inspect_window, visible_windows
from backend.vision_windows import OcrUnavailable, read_frame

FRAME_MAX_BYTES = 420_000
VISION_BODY_BYTES = 580_000
FRAME_MAX_PIXELS = 1_920_000
FRESH_SECONDS = 12
PICK_SECONDS = 30
Surface = Literal["window", "monitor"]
Label = Annotated[str, StringConstraints(max_length=160)]
SECRET = re.compile(
    r"password|passcode|one[\s-]*time|verification code|security code|sign[\s-]*in|log[\s-]*in|"
    r"login|credential|api[\s_-]*key|token|[a-z0-9_-]*secret|password manager|banking|"
    r"checkout|payment|credit card|bitwarden|1password|keepass|lastpass|private message|"
    r"whatsapp|telegram|signal messenger|bank account|bank statement|"
    r"(?:sk-|AIza|gh[pousr]_|trion-gw-|nvapi-)[A-Za-z0-9_-]{6,}|(?:\d[ -]?){12,19}", re.I,
)
VISUAL_QUESTION = re.compile(
    r"\b(?:on (?:my|the|this) screen|screen sharing|what changed|"
    r"(?:explain|read|summarize|describe) (?:this (?:code|error|equation|screen|window)|"
    r"the visible (?:text|code|error|window)|my (?:current )?screen)|"
    r"(?:does|is) this (?:error|code|equation)|where (?:is|are) (?:the|this)|"
    r"which (?:button|application|app)|what (?:application|app) am i)\b", re.I,
)


class Permission(SessionInput):
    approved: Literal[True]
    surface: Surface
    exclusion_words: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]] = Field(
        default_factory=list, max_length=12)
    cloud_screen_consent: bool = Field(default=False, strict=True)


class Source(SessionInput):
    target_id: UUID


class Selected(Source):
    surface: Surface
    label: Label = ""


class Frame(Source):
    jpeg: Annotated[str, StringConstraints(min_length=16, max_length=560_000)]


class UiConsent(Source):
    approved: Literal[True]


class UiSelection(UiConsent):
    window_id: UUID


class Box(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x: float = Field(ge=0)
    y: float = Field(ge=0)
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class ElementReference(BaseModel):
    """Contract for future validation. OCR bounds alone cannot supply an actionable reference."""

    model_config = ConfigDict(extra="forbid")
    target_id: UUID
    frame_utc: AwareDatetime
    frame_width: int = Field(gt=0)
    frame_height: int = Field(gt=0)
    window_identity: str
    monitor_identity: str | None
    screen_origin_x: int
    screen_origin_y: int
    dpi_scale: float = Field(gt=0, le=8, allow_inf_nan=False)
    rectangle: Box
    visible: bool
    enabled: bool
    authorization_scope: Literal["inspect"] = "inspect"


class Word(Box):
    text: Annotated[str, StringConstraints(min_length=1, max_length=96)]


class VisionReasoner(Protocol):
    """Vision adapters consume authorized local evidence with explicit capability metadata."""

    name: str
    accepts_images: bool

    async def answer(self, surface: Surface, question: str, lines: list[list[Word]], changes: list[str]) -> str: ...


class LocalOcrReasoner:
    name = "Local OCR evidence"
    accepts_images = False

    async def answer(self, surface: Surface, question: str, lines: list[list[Word]], changes: list[str]) -> str:
        if "what changed" in question.casefold():
            return ("Newly recognized text: " + " | ".join(changes))[:1200] if changes else (
                "No new OCR lines were observed. Pixel changes and removed text are not assessed here.")
        if re.search(r"\b(?:where|which button)\b", question, re.I):
            for line in lines:
                for word in line:
                    if len(word.text) > 2 and word.text.casefold() in question.casefold():
                        return (f'OCR saw "{word.text}" at frame pixels x {word.x:.0f}, y {word.y:.0f}. '
                                'This is a text location from the top left of the frame.')
        excerpt = " | ".join(line_text(line) for line in lines)[:950]
        for name, explanation in (
            ("ModuleNotFoundError", "Python could not import the named module."),
            ("SyntaxError", "Python could not parse the source at the reported location."),
            ("PermissionError", "The operation was denied access to a resource."),
            ("TimeoutError", "The operation exceeded its allowed waiting time."),
        ):
            if name.casefold() in excerpt.casefold():
                return f"Local OCR saw {name}. {explanation} Visible text: {excerpt}"
        return f"Local OCR read this visible text from the selected {surface}: {excerpt}. Interpretation is unavailable."


def line_text(line: list[Word]) -> str:
    return " ".join(word.text for word in line)


def frame_size(data: bytes) -> tuple[int, int]:
    """Read the encoded JPEG dimensions before handing bytes to Windows codecs."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError("Expected one JPEG frame.")
    index = 2
    while index + 4 < len(data) and data[index] == 255:
        marker = data[index + 1]
        length = int.from_bytes(data[index + 2:index + 4])
        if length < 2 or index + length + 2 > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = int.from_bytes(data[index + 5:index + 7]), int.from_bytes(data[index + 7:index + 9])
            if length >= 8 and 0 < width <= 1600 and 0 < height <= 1600 and width * height <= FRAME_MAX_PIXELS:
                return width, height
            break
        if marker == 0xDA:
            break
        index += length + 2
    raise ValueError("Invalid JPEG dimensions.")


def extract(raw: dict, width: int, height: int) -> tuple[list[list[Word]], bool]:
    lines: list[list[Word]] = []
    count = 0
    sensitive = False
    for row in raw["lines"][:50]:
        if not isinstance(row, dict) or not isinstance(row.get("words"), list):
            continue
        line = []
        for value in row["words"][:48]:
            try:
                word = Word.model_validate(value)
            except ValueError:
                continue
            if word.x + word.width <= width + 1 and word.y + word.height <= height + 1:
                line.append(word)
        combined = " ".join(word.text for word in line)
        sensitive |= bool(SECRET.search(combined) or SECRET.search(combined.replace(" ", "")))
        if count < 240 and line:
            lines.append(line[:240 - count])
            count += len(lines[-1])
    return lines, bool(sensitive or SECRET.search(" ".join(word.text for line in lines for word in line)))


@dataclass
class Grant:
    session_id: UUID
    target_id: UUID
    surface: Surface
    deadline: float
    exclusions: tuple[str, ...]
    phase: str = "selecting"
    frame_utc: datetime | None = None
    fresh_at: float = 0
    width: int = 0
    height: int = 0
    digest: bytes | None = None
    lines: list[list[Word]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    request: bool = False
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    job: asyncio.Task | None = None
    status: str = "Choose a source in the operating system picker."
    captured: int = 0
    windows: dict[UUID, Window] = field(default_factory=dict)
    windows_until: float = 0
    ui_job: asyncio.Task | None = None


class Vision:
    def __init__(self, event: Callable[[str, UUID], None], clock: Callable[[], datetime], elapsed: Callable[[], float],
                 ocr=read_frame) -> None:
        self.event, self.clock, self.elapsed, self.ocr = event, clock, elapsed, ocr
        self.grant: Grant | None = None
        self.reasoner: VisionReasoner = LocalOcrReasoner()

    def status(self, session: UUID, *, pending: bool = False) -> dict:
        providers = {"cloud_available": False, "ocr_provider": "Windows OCR (English US)",
                     "reasoner": self.reasoner.name, "image_model_available": self.reasoner.accepts_images}
        item = self.grant
        if item is None or item.session_id != session:
            return {"phase": "off", **providers}
        fresh = self.elapsed() - item.fresh_at <= FRESH_SECONDS and item.frame_utc is not None
        result = {"phase": item.phase, **providers,
                  "target_id": str(item.target_id), "surface": item.surface, "detail": item.status,
                  "requested": item.request, "frame_utc": item.frame_utc.isoformat() if item.frame_utc else None,
                  "width": item.width, "height": item.height, "captured": item.captured, "fresh": fresh}
        if not pending:
            result["lines"] = [[word.model_dump() for word in line] for line in item.lines] if fresh else []
        return result

    async def authorize(self, entry: Permission) -> None:
        if entry.cloud_screen_consent:
            self.event("cloud_blocked", entry.session_id)
            raise GatewayError("vision_cloud_unavailable", "Cloud screen transmission and trusted billing are unavailable.", 403)
        if entry.surface == "monitor" and entry.exclusion_words:
            raise GatewayError("vision_exclusions_unavailable", "Application exclusions require window capture.", 422)
        await self.stop(entry.session_id)
        self.grant = Grant(entry.session_id, uuid4(), entry.surface, self.elapsed() + PICK_SECONDS,
                           tuple(word.casefold() for word in entry.exclusion_words))
        self.event("screen_authorized", entry.session_id)

    def require(self, entry: Source) -> Grant:
        item = self.grant
        if not item or item.session_id != entry.session_id or item.target_id != entry.target_id:
            raise GatewayError("vision_scope", "Authorize a new screen target.", 403)
        return item

    async def select(self, entry: Selected) -> None:
        item = self.require(entry)
        if item.phase != "selecting" or self.elapsed() > item.deadline or entry.surface != item.surface:
            await self.stop(entry.session_id)
            raise GatewayError("vision_selection", "The selected source did not match the active permission.", 403)
        label = entry.label.casefold()
        generic = re.fullmatch(r"(?:window|application|screen|monitor|display)(?::[\d:-]+)?", label)
        if ((item.surface == "window" and (not label or (generic and item.exclusions)))
                or any(word in label for word in (*item.exclusions, "trion ai")) or SECRET.search(label)):
            self.event("sensitive_blocked", entry.session_id)
            await self.stop(entry.session_id)
            raise GatewayError("vision_sensitive", "The selected window is blocked or its label cannot be verified.", 403)
        item.phase, item.status = "active", "Selected source ready for local inspection."
        self.event("target_selected", entry.session_id)
        self.event("screen_started", entry.session_id)

    async def stop(self, session: UUID, event: str = "screen_stopped") -> None:
        item = self.grant
        if not item or item.session_id != session:
            return
        self.grant = None
        item.lines.clear()
        item.changes.clear()
        item.changed.set()
        jobs = [job for job in (item.job, item.ui_job) if job is not None]
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        self.event(event, session)

    async def frame(self, entry: Frame) -> None:
        item = self.require(entry)
        if item.phase != "active" or item.job is not None:
            raise GatewayError("vision_busy", "Frame processing is unavailable or busy.", 409)
        try:
            raw = base64.b64decode(entry.jpeg, validate=True)
            if len(raw) > FRAME_MAX_BYTES:
                raise ValueError("Frame too large.")
            size = frame_size(raw)
        except ValueError as error:
            self.event("capture_failed", entry.session_id)
            raise GatewayError("vision_frame", "The frame exceeded the JPEG format or size limits.", 422) from error
        item.job = asyncio.create_task(self._inspect(item, raw, size))
        try:
            await item.job
        except asyncio.CancelledError:
            if self.grant is item:
                raise
        finally:
            item.job = None
            item.changed.set()

    async def _inspect(self, item: Grant, raw: bytes, size: tuple[int, int]) -> None:
        stamp, mark = self.clock(), self.elapsed()
        item.request = False
        item.captured += 1
        digest = hashlib.sha256(raw).digest()
        if digest == item.digest:
            if item.lines:
                item.status = "Identical frame. Reused local OCR."
            item.changes = []
        else:
            try:
                rows, sensitive = extract(await self.ocr(raw), *size)
                if sensitive:
                    item.lines, item.changes = [], []
                    item.status = "Sensitive content detected. Evidence withheld."
                    self.event("sensitive_blocked", item.session_id)
                else:
                    previous = {line_text(line) for line in item.lines}
                    current = [line_text(line) for line in rows]
                    item.changes = [line for line in current if line not in previous][:8] if item.frame_utc else []
                    item.lines = rows
                    item.status = "Local OCR completed." if rows else "No readable text was extracted from this frame."
                    self.event("ocr_completed", item.session_id)
            except OcrUnavailable:
                item.lines, item.changes = [], []
                item.status = "Windows OCR is unavailable. Install the English OCR language feature if needed."
                self.event("capture_failed", item.session_id)
                digest = None
        item.digest, item.fresh_at, item.frame_utc = digest, mark, stamp
        item.width, item.height = size

    @staticmethod
    def _window_allowed(item: Grant, window: Window) -> bool:
        label = f"{window.title} {window.app}".casefold()
        return not SECRET.search(label) and not any(term in label for term in (*item.exclusions, "trion ai"))

    async def ui_candidates(self, entry: UiConsent) -> list[dict]:
        item = self.require(entry)
        if item.phase != "active":
            raise GatewayError("vision_scope", "Select a screen source first.", 403)
        item.windows = {uuid4(): window for window in await asyncio.to_thread(visible_windows)
                        if self._window_allowed(item, window)}
        if self.grant is not item:
            return []
        item.windows_until = self.elapsed() + PICK_SECONDS
        return [{"id": str(key), "title": win.title, "application": win.app, "foreground": win.foreground}
                for key, win in item.windows.items()]

    async def ui_inspect(self, entry: UiSelection) -> dict:
        item = self.require(entry)
        window = item.windows.get(entry.window_id)
        if not window or self.elapsed() > item.windows_until or item.phase != "active" or item.ui_job:
            raise GatewayError("vision_window_unavailable", "Refresh the window list and choose a window.", 409)

        async def still_selected() -> bool:
            return any((row.hwnd, row.pid, row.started, row.title, row.x, row.y, row.width, row.height, row.dpi, row.monitor)
                       == (window.hwnd, window.pid, window.started, window.title, window.x, window.y,
                           window.width, window.height, window.dpi, window.monitor)
                       and self._window_allowed(item, row) for row in await asyncio.to_thread(visible_windows))

        if not await still_selected() or self.grant is not item or item.ui_job:
            raise GatewayError("vision_window_changed", "Window changed or became unavailable. Select it again.", 409)
        stamp = self.clock()
        item.ui_job = asyncio.create_task(inspect_window(window))
        try:
            data = await item.ui_job
        except asyncio.CancelledError:
            return {"elements": [], "detail": "Window inspection stopped."}
        except OcrUnavailable:
            raise GatewayError("vision_ui_unavailable", "Windows UI Automation did not respond.", 503) from None
        finally:
            item.ui_job = None
        if self.grant is not item or not await still_selected():
            return {"elements": [], "detail": "The selected window changed during inspection."}
        raw = data.get("elements")
        if not isinstance(raw, list) or data.get("sensitive") or any(
                SECRET.search(str(element.get("name", ""))) for element in raw if isinstance(element, dict)):
            self.event("sensitive_blocked", entry.session_id)
            return {"elements": [], "detail": "Protected or sensitive UI content was withheld."}
        elements = []
        for element in raw[:48]:
            try:
                bounds = Box.model_validate({key: element[key] if key in ("width", "height")
                                             else element[key] - getattr(window, key) for key in ("x", "y", "width", "height")})
                if bounds.x + bounds.width > window.width or bounds.y + bounds.height > window.height:
                    continue
                reference = ElementReference(target_id=entry.window_id, frame_utc=stamp, frame_width=window.width,
                    frame_height=window.height, window_identity=str(entry.window_id), monitor_identity=hex(window.monitor),
                    screen_origin_x=window.x, screen_origin_y=window.y, dpi_scale=window.dpi / 96,
                    rectangle=bounds, visible=True, enabled=element["enabled"])
                elements.append({"id": element["id"], "parent": element["parent"], "name": element["name"],
                                 "type": element["type"], "patterns": element["patterns"],
                                 "reference": reference.model_dump(mode="json")})
            except (KeyError, TypeError, ValueError):
                continue
        return {"title": window.title, "application": window.app, "observed_utc": stamp.isoformat(),
                "elements": elements, "truncated": data.get("truncated") is True,
                "detail": "Read-only UI Automation. On-screen bounds may be occluded."}

    async def answer(self, session: UUID, question: str) -> str:
        item = self.grant
        if not item or item.session_id != session or item.phase != "active":
            return "Start screen sharing and choose an authorized source in Live."
        self.event("visual_question", session)
        if item.frame_utc is None or self.elapsed() - item.fresh_at > FRESH_SECONDS:
            item.changed.clear()
            item.request = True
            try:
                async with asyncio.timeout(9):
                    await item.changed.wait()
            except TimeoutError:
                item.request = False
                return "A fresh frame was unavailable. Check the selected source."
        if self.grant is not item or not item.frame_utc or self.elapsed() - item.fresh_at > FRESH_SECONDS:
            return "A fresh authorized frame was unavailable."
        if not item.lines:
            return item.status
        return await self.reasoner.answer(item.surface, question, item.lines, item.changes)
