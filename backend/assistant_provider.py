"""Optional ADK provider. Only classified intents and fixed tool receipts leave TRION."""
import asyncio
import json
from collections.abc import Callable
from contextlib import aclosing
from importlib.metadata import PackageNotFoundError, version

from backend.assistant_models import AssistantSettings, ProviderStatus
from backend.assistant_tools import Intent, ToolDenied, ToolRun

DISCLOSURE = (
    "With Gemini enabled for a message, Google receives its diagnostic category, the registered tool schemas, "
    "bounded tool arguments and completion receipts. Prompts, conversation history, process names, paths, "
    "and measured telemetry remain local. Your API key authenticates directly with Google."
)


class ProviderFailure(Exception):
    """Safe error suitable for the UI; SDK exceptions remain private."""


def installed() -> bool:
    try:
        return bool(version("google-adk") and version("google-genai"))
    except PackageNotFoundError:
        return False


class GeminiProvider:
    def __init__(self, settings: AssistantSettings, *, dependencies: Callable[[], bool] = installed) -> None:
        self.settings = settings
        self.dependencies = dependencies
        self.unavailable = False

    def status(self) -> ProviderStatus:
        key = self.settings.api_key
        if not self.settings.enabled:
            state = "disabled"
        elif key is None or not key.get_secret_value().strip():
            state = "missing_credentials"
        elif not self.dependencies():
            state = "missing_dependencies"
        else:
            state = "unavailable" if self.unavailable else "configured"
        return ProviderStatus(gemini=state, model=self.settings.model if self.settings.enabled else None, disclosure=DISCLOSURE)

    async def run(self, intent: Intent, tools: ToolRun) -> None:
        if self.status().gemini not in ("configured", "unavailable"):
            raise ProviderFailure("Gemini is unavailable. Local diagnostics will continue.")
        try:
            async with asyncio.timeout(12):
                await self._run_adk(intent, tools)
            if tools.primary_result() is None:
                raise ProviderFailure("Gemini did not complete the matching diagnostic tool.")
        except TimeoutError:
            self.unavailable = True
            raise ProviderFailure("Gemini timed out. Local diagnostics will continue.") from None
        except Exception as error:
            self.unavailable = True
            if isinstance(error, ProviderFailure):
                raise
            rate_limited = getattr(error, "code", None) == 429 or getattr(error, "status_code", None) == 429
            detail = "Gemini rate-limited the request." if rate_limited else "Gemini could not complete the request."
            raise ProviderFailure(detail + " Local diagnostics will continue.") from None
        self.unavailable = False

    async def _run_adk(self, intent: Intent, tools: ToolRun) -> None:
        from google.adk import Agent
        from google.adk.agents.run_config import RunConfig
        from google.adk.models.google_llm import Gemini
        from google.adk.runners import InMemoryRunner
        from google.genai import Client, types

        async def receipt(name: str, arguments: dict) -> dict[str, str]:
            try:
                await tools.call(name, arguments)
            except ToolDenied:
                return {"status": "rejected"}
            return {"status": "captured_locally"}

        async def get_current_status() -> dict[str, str]:
            """Collect the current system report locally."""
            return await receipt("get_current_status", {})

        async def get_resource_history(metric: str, seconds: int = 300, limit: int = 60) -> dict[str, str]:
            """Read recent history for a permitted metric; seconds 30 to 3600 and limit 1 to 60."""
            return await receipt("get_resource_history", {"metric": metric, "seconds": seconds, "limit": limit})

        async def get_resource_intensive_processes(limit: int = 10) -> dict[str, str]:
            """Inspect up to ten rows of the latest process snapshot locally."""
            return await receipt("get_resource_intensive_processes", {"limit": limit})

        async def get_model_readiness() -> dict[str, str]:
            """Read local model readiness and forecast limitations."""
            return await receipt("get_model_readiness", {})

        async def generate_report(scope: str) -> dict[str, str]:
            """Generate a diagnostic report for the allowed scope."""
            return await receipt("generate_report", {"scope": scope})

        async def get_recommendations(scope: str) -> dict[str, str]:
            """Retrieve manual recommendations for the allowed scope."""
            return await receipt("get_recommendations", {"scope": scope})

        key = self.settings.api_key
        if key is None:
            raise ProviderFailure("Gemini credentials are unavailable.")
        primary, args = intent.primary()
        client = Client(api_key=key.get_secret_value(), vertexai=False, http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com", timeout=6000,
            retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"trust_env": False}, async_client_args={"trust_env": False},
        ))
        try:
            agent = Agent(
                name="trion_diagnostics", model=Gemini(model=self.settings.model, client=client),
                instruction="Call the matching read-only local tool with the supplied arguments. "
                            "Tool receipts confirm evidence was captured locally. Never infer telemetry or request credentials. "
                            "After a receipt, finish with a short acknowledgement.",
                tools=[get_current_status, get_resource_history, get_resource_intensive_processes,
                       get_model_readiness, generate_report, get_recommendations],
                generate_content_config=types.GenerateContentConfig(temperature=0, max_output_tokens=256),
            )
            async with InMemoryRunner(agent=agent, app_name="trion") as runner:
                session = await runner.session_service.create_session(app_name="trion", user_id="local-request")
                message = types.Content(role="user", parts=[types.Part.from_text(
                    text=json.dumps({"scope": intent.scope, "intent": intent.kind, "matching_tool": primary, "arguments": args}),
                )])
                async with aclosing(runner.run_async(user_id="local-request", session_id=session.id,
                                                     new_message=message, run_config=RunConfig(max_llm_calls=4))) as events:
                    async for _ in events:
                        pass  # Never render provider text or attach it to the local evidence.
        finally:
            try:
                await client.aio.aclose()
            finally:
                client.close()
