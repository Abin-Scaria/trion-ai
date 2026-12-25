"""Read and patch bounded JSONC while keeping untouched text byte-for-byte."""
import json
import re
from dataclasses import dataclass

from backend.gateway_models import DEFAULT_OUTPUT_TOKENS, GatewayError

MAX_CONFIG = 131_072
PROVIDER_KEY = "trion"
MODEL = "trion-auto"
DEFAULT_MODEL = PROVIDER_KEY + "/" + MODEL
LEX = re.compile(r'"(?:[^"\\\x00-\x1f]|\\.)*"|//[^\r\n]*|/\*[\s\S]*?\*/|,')
WHITESPACE = re.compile(r"[ \t\r\n]*")


def bad_config() -> GatewayError:
    return GatewayError("configuration_invalid", "The OpenCode configuration is malformed or unsupported.", 422)


def unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate")
        result[key] = value
    return result


def reject_constant(value: str) -> None:
    raise ValueError("nonfinite JSON constant")


DECODER = json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=reject_constant)


def jsonc(source: str) -> str:
    masked = LEX.sub(lambda part: re.sub(r"[^\r\n]", " ", part[0]) if part[0].startswith("/") else part[0], source)

    def remove_trailing(part: re.Match) -> str:
        after = WHITESPACE.match(masked, part.end())
        following = after.end() if after else part.end()
        if part[0] != "," or masked[following:following + 1] not in ("}", "]"):
            return part[0]
        before = part.start() - 1
        while before >= 0 and masked[before] in " \t\r\n":
            before -= 1
        return " " if before >= 0 and masked[before] not in "{[,:" else part[0]

    return LEX.sub(remove_trailing, masked)


@dataclass
class Document:
    source: str
    clean: str
    data: dict
    root: int
    bom: bool

    @classmethod
    def read(cls, raw: bytes | None) -> "Document":
        raw = raw if raw is not None else b"{}\n"
        try:
            if len(raw) > MAX_CONFIG:
                raise ValueError("size")
            source = raw.decode("utf-8-sig")
            clean = jsonc(source)
            data = DECODER.decode(clean)
            if not isinstance(data, dict):
                raise ValueError("object")
            return cls(source, clean, data, len(clean) - len(clean.lstrip()), raw.startswith(b"\xef\xbb\xbf"))
        except (UnicodeError, ValueError, RecursionError):
            raise bad_config() from None

    def members(self, start: int) -> dict[str, tuple[int, int]]:
        spans = {}
        index = start + 1
        while True:
            index = WHITESPACE.match(self.clean, index).end()
            if self.clean[index] == "}":
                return spans
            key, end = DECODER.raw_decode(self.clean, index)
            index = WHITESPACE.match(self.clean, end).end() + 1
            value = WHITESPACE.match(self.clean, index).end()
            _, end = DECODER.raw_decode(self.clean, value)
            spans[key] = value, end
            index = WHITESPACE.match(self.clean, end).end()
            if self.clean[index] == ",":
                index += 1

    def patch(self, entry: dict, make_default: bool) -> bytes:
        root = self.members(self.root)
        providers = self.data.get("providers", {})
        if "provider" in self.data or not isinstance(providers, dict):
            raise bad_config()
        if PROVIDER_KEY in providers:
            raise GatewayError("provider_exists", "An existing TRION provider needs manual review.", 409)
        edits: list[tuple[int, int, str]] = []
        top = {}
        if "providers" in root:
            offset = root["providers"][0] + 1
            edits.append((offset, offset, insert({PROVIDER_KEY: entry}, bool(providers), self.source, "    ")))
        else:
            top["providers"] = {PROVIDER_KEY: entry}
        if make_default:
            if "model" in root:
                start, end = root["model"]
                edits.append((start, end, json.dumps(DEFAULT_MODEL)))
            else:
                top["model"] = DEFAULT_MODEL
        if top:
            edits.append((self.root + 1, self.root + 1, insert(top, bool(root), self.source, "  ")))
        result = self.source
        for start, end, replacement in sorted(edits, reverse=True):
            result = result[:start] + replacement + result[end:]
        output = result.encode("utf-8-sig" if self.bom else "utf-8")
        check = Document.read(output).data
        if check.get("providers", {}).get(PROVIDER_KEY) != entry or (make_default and check.get("model") != DEFAULT_MODEL):
            raise bad_config()
        return output


def insert(values: dict, has_existing: bool, source: str, indent: str) -> str:
    newline = "\r\n" if "\r\n" in source else "\n"
    fields = (json.dumps(key) + ": " + json.dumps(value, separators=(", ", ": ")) for key, value in values.items())
    return newline + indent + ("," + newline + indent).join(fields) + ("," if has_existing else "") + newline


def provider(endpoint: str, token_path: str, context_allowance: int = 8192) -> dict:
    if any(character in token_path for character in "{}\r\n"):
        raise GatewayError("unsafe_path", "OpenCode cannot safely reference the credential path.", 409)
    return {
        "name": "TRION",
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": endpoint, "apiKey": "{file:" + token_path + "}"},
        "models": {MODEL: {
            "name": "TRION Auto",
            "capabilities": {"input": ["text"], "output": ["text"]},
            "limit": {"context": context_allowance, "output": DEFAULT_OUTPUT_TOKENS},
        }},
    }
