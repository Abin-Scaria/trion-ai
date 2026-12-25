"""Bounded, read-only Windows tool discovery and documented setup guidance."""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from backend.gateway_models import GatewayError
from backend.integration_files import read_file

VERSION = "2.2.1"


@dataclass(frozen=True)
class Adapter:
    id: str
    name: str
    instructions: str
    documentation: str
    binaries: tuple[str, ...] = ()
    extension: str = ""
    automatic_version: str = ""


ADAPTERS = {item.id: item for item in (
    Adapter("opencode", "OpenCode", "Use the global providers map and TRION Auto. Project and custom config can override the default.",
            "https://opencode.ai/docs/providers/", ("opencode",), automatic_version=VERSION),
    Adapter("cline", "Cline", "Select OpenAI Compatible. Enter the endpoint, scoped API key and model ID.",
            "https://docs.cline.bot/provider-config/openai-compatible", ("cline",), "saoudrizwan.claude-dev"),
    Adapter("continue", "Continue", "In local YAML add an openai model with apiBase, model and an apiKey secret reference. Use Chat Completions.",
            "https://docs.continue.dev/customize/model-providers/top-level/openai", (), "continue.continue"),
    Adapter("aider", "Aider", "Use a session-local OPENAI_API_BASE and OPENAI_API_KEY. Select openai/trion-auto and keep edit-format acceptance separate.",
            "https://aider.chat/docs/llms/openai-compat.html", ("aider",)),
    Adapter("roo", "Roo Code", "Select OpenAI Compatible and enter the endpoint, scoped key and model ID.",
            "https://docs.roocode.com/providers/openai-compatible", (), "rooveterinaryinc.roo-cline"),
    Adapter("kilo", "Kilo Code", "In the VS Code extension select OpenAI Compatible and enter the endpoint, scoped key and model ID.",
            "https://kilo.ai/docs/ai-providers/openai-compatible", ("kilo",), "kilocode.kilo-code"),
    Adapter("cursor", "Cursor", "", "", ("cursor",)),
    Adapter("claude", "Claude Code", "", "", ("claude",)),
    Adapter("codex", "Codex CLI", "", "", ("codex",)),
    Adapter("windsurf", "Windsurf", "", "", ("windsurf",)),
    Adapter("custom", "Custom Chat Completions client", "Set the base URL, trion-auto and a dedicated Bearer token. Use the Chat Completions API.",
            ""),
)}


@dataclass(frozen=True)
class Detection:
    installed: bool
    version: str | None
    state: str


@dataclass
class Discovery:
    home: Path
    roaming: Path
    local: Path
    env: dict[str, str]

    @classmethod
    def windows(cls) -> "Discovery":
        home = Path.home()
        return cls(home, Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")),
                   Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")), dict(os.environ))

    def detect(self) -> dict[str, Detection]:
        locations = [self.roaming / "npm", self.local / "Microsoft" / "WinGet" / "Links",
                     self.local / "Programs", *[Path(path) for path in self.env.get("PATH", "").split(os.pathsep)[:64] if path]]
        locations = [path for path in dict.fromkeys(locations) if path.is_absolute()
                     and not path.anchor.startswith("\\\\") and ".." not in path.parts
                     and not any(":" in part for part in path.parts[1:])]
        extensions: dict[str, str] = {}
        root = self.home / ".vscode" / "extensions"
        try:
            from itertools import islice
            for path in islice(root.iterdir(), 512):
                match = re.fullmatch(r"([A-Za-z0-9_.-]+?)-(\d+\.\d+\.\d+(?:-[a-z0-9-]+)?)", path.name)
                if match and path.is_dir():
                    key, version = match.groups()
                    # Extension directories can coexist during an upgrade.
                    version = re.match(r"\d+\.\d+\.\d+", version)[0]
                    prior = extensions.get(key.casefold(), "0.0.0")
                    if tuple(map(int, version.split("."))) >= tuple(map(int, prior.split("."))):
                        extensions[key.casefold()] = version
        except OSError:
            pass
        result: dict[str, Detection] = {}
        for adapter in ADAPTERS.values():
            launcher = any((directory / (command + suffix)).is_file()
                           for command in adapter.binaries for directory in locations for suffix in (".exe", ".cmd"))
            version = extensions.get(adapter.extension)
            if adapter.id == "opencode":
                version = self.open_code_version() if launcher else None
            installed = launcher or version is not None
            state = ("detected" if version == adapter.automatic_version else "version_unsupported" if version else
                     "compatibility_unknown") if adapter.automatic_version and installed else (
                     "unsupported" if not adapter.instructions else "manual_setup_required" if installed or adapter.id == "custom"
                     else "not_installed")
            result[adapter.id] = Detection(installed, version, state)
        return result

    def open_code_version(self) -> str | None:
        base = self.roaming / "npm"
        package = base / "node_modules" / "@opencode" / "cli"
        try:
            if not (base / "opencode.cmd").is_file() or not (package / "bin" / "opencode.exe").is_file():
                return None
            raw = read_file(package / "package.json", 32_768)
            metadata = json.loads(raw) if raw else {}
            version = metadata.get("version")
            if metadata.get("name") == "@opencode/cli" and isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version):
                return version
        except (OSError, AttributeError, ValueError, GatewayError):
            pass
        return None

    def config(self) -> tuple[Path, bytes | None]:
        if any(self.env.get(key) for key in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT", "XDG_CONFIG_HOME")):
            raise GatewayError("custom_configuration", "An OpenCode configuration override requires manual setup.", 409)
        directory = self.home / ".config" / "opencode"
        choices = [(directory / name, read_file(directory / name))
                   for name in ("opencode.json", "opencode.jsonc", "config.json")]
        found = [(path, data) for path, data in choices if data is not None]
        if len(found) > 1 or (found and found[0][0].name == "config.json"):
            raise GatewayError("configuration_precedence", "Multiple or legacy global configuration files require manual review.", 409)
        return found[0] if found else choices[0]
