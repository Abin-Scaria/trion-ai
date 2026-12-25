"""Bounded models shared by the local listener and the owner controls."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

MAX_BODY = 256_000
MAX_RESPONSE = 2_097_152
MAX_LINE = 65_536
DEFAULT_OUTPUT_TOKENS = 512
PROFILE = Literal["automatic", "coding", "general", "reasoning", "vision", "local-only"]
GATEWAY_PROVIDER = Literal["nvidia", "gemini", "openai", "ollama"]
SUPPORT = ("nvidia", "gemini", "openai", "ollama")
Label = Annotated[str, StringConstraints(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")]
ModelId = Annotated[str, StringConstraints(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")]
CallId = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
FunctionName = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Content = Annotated[str, StringConstraints(max_length=65_536)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TextPart(Strict):
    type: Literal["text"]
    text: Content


class FunctionCall(Strict):
    name: FunctionName
    arguments: Content


class ToolCall(Strict):
    id: CallId
    type: Literal["function"]
    function: FunctionCall


class Message(Strict):
    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: Content | Annotated[list[TextPart], Field(min_length=1, max_length=32)] | None = None
    tool_call_id: CallId | None = None
    tool_calls: Annotated[list[ToolCall], Field(min_length=1, max_length=16)] | None = None

    @model_validator(mode="after")
    def validate_role(self):
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError("Tool messages require an ID.")
        if self.tool_calls is not None and self.role != "assistant":
            raise ValueError("Only assistant messages may include tool calls.")
        if self.content is None and self.tool_calls is None:
            raise ValueError("Message content is required.")
        return self


class Function(Strict):
    name: FunctionName
    description: Annotated[str, Field(max_length=2048)] | None = None
    parameters: dict | None = None
    strict: bool | None = None


class Tool(Strict):
    type: Literal["function"]
    function: Function


class NamedFunction(Strict):
    name: FunctionName


class ToolChoice(Strict):
    type: Literal["function"]
    function: NamedFunction


class StreamOptions(Strict):
    include_usage: bool


class Chat(Strict):
    model: Literal["trion-auto"]
    messages: Annotated[list[Message], Field(min_length=1, max_length=80)]
    tools: Annotated[list[Tool], Field(min_length=1, max_length=16)] | None = None
    tool_choice: Literal["auto", "none", "required"] | ToolChoice | None = None
    stream: bool = False
    stream_options: StreamOptions | None = None
    max_tokens: Annotated[int, Field(ge=1, le=8192)] | None = None
    max_completion_tokens: Annotated[int, Field(ge=1, le=8192)] | None = None
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    top_p: Annotated[float, Field(gt=0, le=1)] | None = None
    n: Literal[1] = 1

    @model_validator(mode="after")
    def validate_chat(self):
        if self.max_tokens is not None and self.max_completion_tokens is not None:
            raise ValueError("Specify one output token limit.")
        if self.stream_options and not self.stream:
            raise ValueError("Stream options require streaming.")
        names = {tool.function.name for tool in self.tools or []}
        if len(names) != len(self.tools or []) or (self.tool_choice and not names):
            raise ValueError("Provide unique function declarations.")
        if isinstance(self.tool_choice, ToolChoice) and self.tool_choice.function.name not in names:
            raise ValueError("Selected function is undeclared.")
        seen: set[str] = set()
        pending: set[str] = set()
        for message in self.messages:
            if pending and message.role != "tool":
                raise ValueError("Complete the outstanding tool call messages in order.")
            if message.tool_call_id is not None:
                if message.tool_call_id not in pending:
                    raise ValueError("Tool result ID is unknown or duplicated.")
                pending.remove(message.tool_call_id)
            for call in message.tool_calls or []:
                if call.id in seen:
                    raise ValueError("Duplicate tool call ID.")
                seen.add(call.id)
                pending.add(call.id)
        if pending:
            raise ValueError("Tool results are missing.")
        return self

    @property
    def needs_tools(self) -> bool:
        return bool(self.tools or any(message.role == "tool" or message.tool_calls for message in self.messages))

    @property
    def output_limit(self) -> int:
        return self.max_tokens or self.max_completion_tokens or DEFAULT_OUTPUT_TOKENS


class Target(Strict):
    provider: GATEWAY_PROVIDER
    model: ModelId | None = None
    credential_id: Annotated[UUID, Field(strict=False)] | None = None
    profiles: Annotated[list[Literal["coding", "general", "reasoning"]], Field(min_length=1, max_length=3)] = Field(
        default_factory=lambda: ["coding", "general", "reasoning"])
    account: Label | None = None
    project: Label | None = None
    remote_consent: bool = False
    paid_opt_in: bool = False
    day_cents: Annotated[int, Field(ge=0, le=100_000)] = 0
    month_cents: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    day_requests: Annotated[int, Field(ge=1, le=10_000)] = 100
    day_tokens: Annotated[int, Field(ge=1, le=10_000_000)] = 250_000

    @model_validator(mode="after")
    def validate_target(self):
        if self.provider == "ollama":
            if any((self.credential_id, self.account, self.project, self.remote_consent, self.paid_opt_in,
                    self.day_cents, self.month_cents)):
                raise ValueError("Local Ollama uses no credential or external budget.")
        elif not self.model or not self.credential_id:
            raise ValueError("Remote routes require an explicit model and vault entry.")
        return self


class Policy(Strict):
    profile: PROFILE = "automatic"
    local_fallback: bool = True
    failover: bool = True
    cross_provider_context: bool = False
    free_only: bool = True
    max_concurrent: Annotated[int, Field(ge=1, le=4)] = 2
    max_context_tokens: Annotated[int, Field(ge=512, le=131_072)] = 8192
    targets: Annotated[list[Target], Field(max_length=4)] = Field(default_factory=lambda: [Target(provider="ollama")])

    @model_validator(mode="after")
    def unique_targets(self):
        if len({target.provider for target in self.targets}) != len(self.targets):
            raise ValueError("Use one authorized route per provider.")
        return self


class ClientLabel(Strict):
    label: Label


class GatewayError(Exception):
    def __init__(self, code: str, message: str, status: int = 503, *, retry: int = 0) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.retry = code, message, status, retry

    def payload(self) -> dict:
        return {"error": {"message": self.message, "type": "invalid_request_error" if self.status < 500 else
                          "server_error", "param": None, "code": self.code}}
