"""Owner-controlled Live session contracts."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Phase = Literal["inactive", "connecting", "ready", "listening", "understanding", "thinking", "speaking", "executing",
                "awaiting_confirmation", "interrupted", "reconnecting", "paused", "error", "ended"]
Provider = Literal["local", "ollama", "gemini_live", "openai_realtime", "nvidia"]
Mode = Literal["intelligent", "always", "silent"]


class SessionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID


class Companion(SessionInput):
    visible: bool = Field(strict=True)


class Start(SessionInput):
    microphone: bool = Field(default=False, strict=True)
    microphone_consent: bool = Field(default=False, strict=True)
    cloud_audio_consent: bool = Field(default=False, strict=True)
    actions_consent: bool = Field(default=False, strict=True)
    provider: Provider = "local"
    language: Literal["en-US", "en-IN", "ml-IN", "mixed"] = "en-US"
    max_seconds: int = Field(default=600, ge=30, le=900, strict=True)
    transcript: bool = Field(default=False, strict=True)
    speaker_muted: bool = Field(default=False, strict=True)


class Preferences(SessionInput):
    mode: Mode = "intelligent"
    speak_errors: bool = Field(default=True, strict=True)
    volume: int = Field(default=65, ge=0, le=100, strict=True)
    voice: Annotated[str, StringConstraints(max_length=120)] | None = None


class Control(SessionInput):
    operation: Literal["pause", "resume", "retry", "mute", "unmute", "interrupt", "cancel_action", "end", "emergency"]
    microphone_consent: bool = Field(default=False, strict=True)


class Text(SessionInput):
    request_id: UUID
    visual: bool = Field(default=False, strict=True)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Confirm(SessionInput):
    action_id: UUID
    approved: Literal[True]
