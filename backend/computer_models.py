"""Computer Use types shared by the local policy, backend and runtime."""
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from backend.live_models import SessionInput
from backend.vision import SECRET


class Kind(StrEnum):
    MOVE_POINTER = "move_pointer"
    CLICK_ELEMENT = "click_element"
    CLICK_COORDINATE = "click_coordinate"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    SCROLL = "scroll"
    FOCUS_ELEMENT = "focus_element"
    TYPE_TEXT = "type_text"
    PRESS_KEY = "press_key"
    KEYBOARD_SHORTCUT = "keyboard_shortcut"
    SELECT_ELEMENT = "select_element"
    INVOKE_ELEMENT = "invoke_element"
    WAIT_FOR_ELEMENT = "wait_for_element"
    INSPECT_RESULT = "inspect_result"
    CANCEL_ACTION = "cancel_action"


SUPPORTED = frozenset(Kind) - {Kind.MOVE_POINTER, Kind.KEYBOARD_SHORTCUT}
Shortcut = Literal["ctrl_shift_f11", "ctrl_alt_f11", "disabled"]


class Prepare(SessionInput):
    approved: Literal[True]
    shortcut: Shortcut = "ctrl_shift_f11"


class Permission(SessionInput):
    approved: Literal[True]
    target_id: UUID
    capture_id: UUID
    actions: list[Kind] = Field(min_length=1, max_length=len(SUPPORTED))
    duration_seconds: int = Field(default=120, ge=20, le=180, strict=True)


class Command(SessionInput):
    request_id: UUID
    instruction: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=220)]
    delay_seconds: Literal[0, 3] = 0


class TargetedCommand(Command):
    target_id: UUID
    capture_id: UUID


class Control(SessionInput):
    operation: Literal["disable", "pause", "cancel", "emergency"]


@dataclass(frozen=True)
class Intent:
    kind: Kind
    element: str
    expected: str
    value: str = ""


FIXED = {
    "click settings": Intent(Kind.CLICK_ELEMENT, "settings", "Settings panel appears"),
    "invoke settings": Intent(Kind.INVOKE_ELEMENT, "settings", "Settings panel appears"),
    "focus notes": Intent(Kind.FOCUS_ELEMENT, "notes", "Notes field has focus"),
    "focus the notes field": Intent(Kind.FOCUS_ELEMENT, "notes", "Notes field has focus"),
    "select details": Intent(Kind.SELECT_ELEMENT, "details", "Details tab is selected"),
    "select overview": Intent(Kind.SELECT_ELEMENT, "overview", "Overview tab is selected"),
    "press enter": Intent(Kind.PRESS_KEY, "notes", "Notes Enter count increases"),
    "scroll down": Intent(Kind.SCROLL, "scroll", "Scroll position increases", "down"),
    "scroll up": Intent(Kind.SCROLL, "scroll", "Scroll position decreases", "up"),
    "click pointer test": Intent(Kind.CLICK_COORDINATE, "pointer", "Pointer test records a left click"),
    "double click pointer test": Intent(Kind.DOUBLE_CLICK, "pointer", "Pointer test records a double click"),
    "right click pointer test": Intent(Kind.RIGHT_CLICK, "pointer", "Pointer test records a right click"),
    "wait for settings": Intent(Kind.WAIT_FOR_ELEMENT, "settings_result", "Settings panel appears"),
    "inspect result": Intent(Kind.INSPECT_RESULT, "result", "Read visible Workbench status"),
    "cancel action": Intent(Kind.CANCEL_ACTION, "", "Pending action is cancelled"),
    "stop computer control": Intent(Kind.CANCEL_ACTION, "", "Pending action is cancelled"),
}
CONTROL_PHRASE = re.compile(r"^(?:(?:please|can you|could you) )?(?:click|invoke|focus|select|press|scroll|"
                            r"double[ -]click|right[ -]click|type|wait for|move (?:the )?pointer|"
                            r"open (?:a )?new (?:browser )?tab|cancel action|stop computer control|inspect result)\b", re.I)


def plan(instruction: str) -> Intent | None:
    normalized = re.sub(r"^(?:(?:please|can you|could you) )+", "", " ".join(instruction.strip().split()), flags=re.I)
    normalized = normalized.casefold().rstrip(".?!")
    normalized = normalized.replace("double-click", "double click").replace("right-click", "right click")
    normalized = normalized.replace("the settings button", "settings").replace("settings button", "settings")
    if normalized in FIXED:
        return FIXED[normalized]
    if normalized.startswith("type "):
        phrase = re.sub(r"^(?:(?:please|can you|could you) )*type ", "", instruction, flags=re.I).strip()
        if not phrase or len(phrase) > 180 or not all(character.isprintable() for character in phrase) or SECRET.search(phrase):
            return None
        return Intent(Kind.TYPE_TEXT, "notes", "Notes contains the requested text", phrase)
    return None
