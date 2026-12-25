"""Private browser context per approved task. A bounded pipe carries only registered operations."""
import asyncio
import json
import shutil
import time
from pathlib import Path

from backend.applications import Step


class BrowserAdapter:
    def __init__(self, executable: Path, *, fixture: bool = False):
        self.executable = executable
        self.fixture = fixture
        self.worker = None

    async def launch(self) -> dict:
        node = shutil.which("node.exe")
        if not node or not self.executable.is_file():
            raise OSError
        start = time.monotonic()
        script = Path(__file__).resolve().parents[1] / "frontend" / "application-browser.cjs"
        self.worker = await asyncio.create_subprocess_exec(
            node, str(script), str(self.executable), "fixture" if self.fixture else "public",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=8192)
        response = await self.read()
        if not response.get("ready"):
            raise PermissionError
        return {"executable": self.executable.name, "title": "Temporary browser", "version": response["version"],
                "launch_ms": round((time.monotonic() - start) * 1000)}

    async def read(self) -> dict:
        line = await self.worker.stdout.readline()
        if not line:
            raise RuntimeError("Browser closed")
        response = json.loads(line)
        if not response.get("verified"):
            raise PermissionError
        return response

    async def perform(self, step: Step) -> dict:
        if not self.worker or self.worker.returncode is not None:
            raise PermissionError
        self.worker.stdin.write(json.dumps({"operation": step.operation, "url": step.value}).encode() + b"\n")
        await self.worker.stdin.drain()
        return await self.read()

    async def close(self) -> None:
        if self.worker and self.worker.returncode is None:
            self.worker.stdin.close()
            try:
                await asyncio.wait_for(self.worker.wait(), 5)
            except TimeoutError:
                self.worker.kill()
                await self.worker.wait()
