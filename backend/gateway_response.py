"""Normalize completion responses without forwarding provider metadata or errors."""
import json
from dataclasses import dataclass, field

from pydantic import TypeAdapter, ValidationError

from backend.gateway_adapters import invalid_response
from backend.gateway_models import CallId, FunctionName, ToolCall

call_id = TypeAdapter(CallId)
function_name = TypeAdapter(FunctionName)
FINISH = ("stop", "length", "tool_calls", "content_filter")


def usage(raw: object) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    fields = {key: raw[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens")
              if type(raw.get(key)) is int and 0 <= raw[key] <= 10_000_000}
    return fields or None


def text(value: object) -> str:
    if not isinstance(value, str):
        raise invalid_response()
    return value


@dataclass
class Normalizer:
    identity: str
    created: int
    tools: set[str]
    secret: str | None
    calls: dict[int, str] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)
    traces: dict[str, str] = field(default_factory=dict)
    metering: dict[str, int] | None = None
    finished: bool = False

    def screen(self, key: str, value: str) -> str:
        if self.secret:
            joined = self.traces.get(key, "") + value
            if self.secret in joined:
                raise invalid_response()
            self.traces[key] = joined[-len(self.secret):]
        return value

    def normalize(self, raw: dict, stream: bool) -> dict:
        choices = raw.get("choices")
        current_usage = usage(raw.get("usage"))
        self.metering = current_usage or self.metering
        if not isinstance(choices, list) or len(choices) > 1 or (not choices and not (stream and current_usage)):
            raise invalid_response()
        result = {"id": "chatcmpl-" + self.identity, "object": "chat.completion.chunk" if stream else "chat.completion",
                  "created": self.created, "model": "trion-auto", "choices": []}
        if current_usage:
            result["usage"] = current_usage
        if not choices:
            return result
        choice = choices[0]
        if not isinstance(choice, dict):
            raise invalid_response()
        key = "delta" if stream else "message"
        body = choice.get(key)
        finish = choice.get("finish_reason")
        if self.finished or not isinstance(body, dict) or choice.get("index", 0) != 0 or (
                finish not in FINISH and (finish is not None or not stream)):
            raise invalid_response()
        safe: dict = {} if stream else {"role": "assistant", "content": None}
        if body.get("role") is not None:
            if body["role"] != "assistant":
                raise invalid_response()
            safe["role"] = "assistant"
        if body.get("content") is not None:
            safe["content"] = self.screen("content", text(body["content"]))
        calls = body.get("tool_calls")
        if calls:
            if not self.tools or not isinstance(calls, list) or len(calls) > 16:
                raise invalid_response()
            safe["tool_calls"] = [self.tool(value, stream, index) for index, value in enumerate(calls)]
        if finish is not None:
            if self.calls and (finish != "tool_calls" or self.calls.keys() != self.names.keys()):
                raise invalid_response()
            if finish == "tool_calls" and not self.calls:
                raise invalid_response()
            self.finished = True
        result["choices"].append({"index": 0, key: safe, "finish_reason": finish})
        return result

    def tool(self, value: dict, stream: bool, index: int) -> dict:
        try:
            if not stream:
                call = ToolCall.model_validate(value)
                if call.function.name not in self.tools or call.id in self.calls.values():
                    raise invalid_response()
                self.calls[index] = self.screen(f"id{index}", call.id)
                self.names[index] = self.screen(f"name{index}", call.function.name)
                self.screen(f"arguments{index}", call.function.arguments)
                return call.model_dump()
            if not isinstance(value, dict) or type(value.get("index")) is not int:
                raise invalid_response()
            index = value["index"]
            if not 0 <= index < 16:
                raise invalid_response()
            result: dict = {"index": index}
            if value.get("type") not in (None, "function"):
                raise invalid_response()
            if value.get("id") is not None:
                identity = call_id.validate_python(value["id"], strict=True)
                existing = self.calls.get(index)
                if existing != identity and (existing is not None or identity in self.calls.values()):
                    raise invalid_response()
                if existing is None:
                    self.calls[index] = self.screen(f"id{index}", identity)
                    result.update(id=identity, type="function")
            if index not in self.calls:
                raise invalid_response()
            part = value.get("function")
            if not isinstance(part, dict):
                raise invalid_response()
            function = {}
            if part.get("name"):
                name = function_name.validate_python(part["name"], strict=True)
                existing_name = self.names.get(index)
                if name not in self.tools or (existing_name is not None and existing_name != name):
                    raise invalid_response()
                if existing_name is None:
                    self.names[index] = self.screen(f"name{index}", name)
                    function["name"] = name
            if part.get("arguments") is not None:
                function["arguments"] = self.screen(f"arguments{index}", text(part["arguments"]))
            result["function"] = function
            return result
        except ValidationError:
            raise invalid_response() from None


def encode_event(value: dict) -> bytes:
    return b"data: " + json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n\n"
