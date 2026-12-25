"""Windows desktop speech. Child processes run fixed scripts with local, bounded input."""
import asyncio
import base64
import ctypes
import json
import math
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from backend.desktop_actions import PACKAGES, system_directory

PREFIX = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
"""
INVENTORY = """
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voices = @($synth.GetInstalledVoices() | Where-Object Enabled | ForEach-Object {
        @{name = $_.VoiceInfo.Name; culture = $_.VoiceInfo.Culture.Name}
    })
    $recognizers = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | ForEach-Object {
        $_.Culture.Name
    })
    $packages = @(Get-StartApps -ErrorAction SilentlyContinue | Where-Object {
        $_.AppID -in @('SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify', '5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App')
    } | ForEach-Object AppID)
    @{voices = $voices; recognizers = $recognizers; packages = $packages} | ConvertTo-Json -Compress -Depth 3
} finally { $synth.Dispose() }
"""
# Run alongside free dictation. Never bias recognition toward an executable action.
TELEMETRY_GRAMMAR = """
    $choices = [System.Speech.Recognition.Choices]::new([string[]]@(
        'Check my CPU', 'What is my CPU usage', 'Check my RAM', 'How much RAM is available',
        'What is my RAM usage', 'Check CPU', 'Check RAM', 'Check my memory',
        'What is my current CPU usage', 'How much CPU am I using', 'How much memory am I using'
    ))
    $builder = [System.Speech.Recognition.GrammarBuilder]::new($choices)
    $builder.Culture = $profile.Culture
    $grammar = [System.Speech.Recognition.Grammar]::new($builder)
    $grammar.Name = 'telemetry'
    $engine.LoadGrammar($grammar)
"""
RECOGNIZE = """
$engine = $null
$rejected = $null
$done = $null
try {
    $profile = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
        Where-Object {$_.Culture.Name -eq 'en-US'} | Select-Object -First 1
    if ($null -eq $profile) { throw 'No installed English dictation engine' }
    $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($profile)
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
""" + TELEMETRY_GRAMMAR + """
    $engine.SetInputToDefaultAudioDevice()
    $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(4)
    $engine.BabbleTimeout = [TimeSpan]::FromSeconds(4)
    $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(1000)
    $engine.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(1600)
    $rejected = Register-ObjectEvent -InputObject $engine -EventName SpeechRecognitionRejected -SourceIdentifier TrionRejected
    $done = Register-ObjectEvent -InputObject $engine -EventName RecognizeCompleted -SourceIdentifier TrionCompleted
    $engine.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Single)
    Write-Output '{"event":"listening"}'
    $watch = [Diagnostics.Stopwatch]::StartNew()
    while ($watch.Elapsed.TotalSeconds -lt 10) {
        $completion = Get-Event -SourceIdentifier TrionCompleted -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($completion) {
            $outcome = $completion.SourceEventArgs
            if ($outcome.Error) { throw $outcome.Error }
            if ($outcome.Result) {
                $speech = $outcome.Result
                @{event = 'result'; text = $speech.Text; confidence = $speech.Confidence} | ConvertTo-Json -Compress
            } elseif ($outcome.BabbleTimeout -or (Get-Event -SourceIdentifier TrionRejected -ErrorAction SilentlyContinue)) {
                Write-Output '{"event":"rejected"}'
            }
            break
        }
        @{event = 'level'; level = $engine.AudioLevel} | ConvertTo-Json -Compress
        Start-Sleep -Milliseconds 100
    }
} finally {
    if ($engine) { $engine.RecognizeAsyncCancel(); $engine.Dispose() }
    if ($rejected) { Unregister-Event -SourceIdentifier TrionRejected -ErrorAction SilentlyContinue }
    if ($done) { Unregister-Event -SourceIdentifier TrionCompleted -ErrorAction SilentlyContinue }
}
"""
SYNTHESIZE = """
$inputData = [Console]::In.ReadToEnd() | ConvertFrom-Json
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    if ($inputData.voice) { $synth.SelectVoice([string]$inputData.voice) }
    $synth.Rate = [int]$inputData.rate
    $synth.Volume = [int]$inputData.volume
    if ($inputData.output_null) { $synth.SetOutputToNull() }
    $synth.Speak([string]$inputData.text)
} finally { $synth.Dispose() }
"""
LIVE_SYNTHESIZE = SYNTHESIZE.replace(
    "$synth.Speak([string]$inputData.text)", """
    $code = @'
using System;
using System.Speech.Synthesis;
public static class TrionSpeechEvents {
    public static void Speak(SpeechSynthesizer synth, string text) {
        synth.SpeakStarted += delegate { Console.WriteLine("speaking"); };
        synth.Speak(text);
        Console.WriteLine("completed");
    }
}
'@
    Add-Type -TypeDefinition $code -ReferencedAssemblies ([System.Speech.Synthesis.SpeechSynthesizer].Assembly.Location)
    [TrionSpeechEvents]::Speak($synth, [string]$inputData.text)
""")


class VoiceCard(BaseModel):
    name: str
    culture: str


class Providers(BaseModel):
    microphones: int = 0
    microphone_names: list[str] = Field(default_factory=list)
    voices: list[VoiceCard] = Field(default_factory=list)
    recognizers: list[str] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list, exclude=True)
    probe: str = "unchecked"


class SpeechSettings(BaseModel, extra="forbid"):
    voice: str | None = Field(default=None, max_length=120)
    rate: int = Field(default=0, ge=-5, le=5, strict=True)
    volume: int = Field(default=65, ge=0, le=100, strict=True)
    speak: bool = Field(default=True, strict=True)
    sensitivity: float = Field(default=.6, ge=.1, le=.99, allow_inf_nan=False)


class SpeechUnavailable(Exception):
    pass


def accepted_transcript(text: str, confidence: float) -> str | None:
    """Keep fragments and unreliable dictation out of intent routing."""
    text = text.strip()
    if not math.isfinite(confidence) or not .55 <= confidence <= 1:
        return None
    if text.casefold().rstrip(".!") == "stop":
        return text  # Preserve the existing Workbench stop command.
    if len(text) > 500 or len(re.findall(r"\b[\w']+\b", text)) < 2:
        return None
    text = re.sub(r"\bc[.\s]+p[.\s]+u\b", "CPU", text, flags=re.I)
    return re.sub(r"\br[.\s]+a[.\s]+m\b", "RAM", text, flags=re.I)


class LocalRecognizer(Protocol):
    """One bounded utterance. Release capture on return, failure and cancellation."""

    async def recognize(self, notify: Callable[[str, float], None]) -> str | None: ...


class WindowsSpeech:
    def __init__(self, recognizer: LocalRecognizer | None = None) -> None:
        self.recognizer = recognizer

    def _start(self, script: str, *, capture: bool = True) -> subprocess.Popen:
        powershell = system_directory() / Path("WindowsPowerShell/v1.0/powershell.exe")
        command = base64.b64encode((PREFIX + script).encode("utf-16-le")).decode("ascii")
        try:
            return subprocess.Popen(
                [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                stdin=subprocess.PIPE if script in (SYNTHESIZE, LIVE_SYNTHESIZE) else subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=0x08000000,
            )
        except OSError:
            raise SpeechUnavailable("Windows desktop speech could not start.") from None

    @staticmethod
    async def _release(process: subprocess.Popen) -> None:
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await asyncio.to_thread(process.wait)

    async def inventory(self) -> Providers:
        count, names = microphone_inventory()
        process = self._start(INVENTORY)
        try:
            async with asyncio.timeout(8):
                output, _ = await asyncio.to_thread(process.communicate)
            if process.returncode or len(output) > 32768:
                raise SpeechUnavailable("Installed speech providers could not be read.")
            data = json.loads(output)
            return Providers(microphones=count, microphone_names=names, voices=data.get("voices", [])[:20],
                             recognizers=data.get("recognizers", [])[:20],
                             packages=[item for item in data.get("packages", []) if item in PACKAGES.values()],
                             probe="ready")
        except (TimeoutError, ValueError):
            raise SpeechUnavailable("Windows speech inventory is unavailable.") from None
        finally:
            await self._release(process)

    async def recognize(self, notify: Callable[[str, float], None]) -> str | None:
        if self.recognizer is not None:
            async with asyncio.timeout(14):
                try:
                    return await self.recognizer.recognize(notify)
                except (OSError, ValueError, RuntimeError) as exc:
                    raise SpeechUnavailable("Local recognition failed. Use text input.") from exc
        return await self._dictation(notify)

    async def _dictation(self, notify: Callable[[str, float], None]) -> str | None:
        process = self._start(RECOGNIZE)
        try:
            async with asyncio.timeout(14):
                while raw := await asyncio.to_thread(process.stdout.readline, 4096):
                    row = json.loads(raw)
                    if row["event"] == "listening":
                        notify("listening", 0)
                    elif row["event"] == "level":
                        notify("listening", min(1., max(0., float(row["level"]) / 100)))
                    elif row["event"] == "result":
                        text = accepted_transcript(str(row["text"]), float(row["confidence"]))
                        notify("transcribing" if text else "rejected", 0)
                        return text
                    elif row["event"] == "rejected":
                        notify("rejected", 0)
                        return None
                if await asyncio.to_thread(process.wait):
                    raise SpeechUnavailable("The microphone or English dictation provider could not be used.")
                return None
        except (TimeoutError, ValueError, KeyError):
            raise SpeechUnavailable("The local capture timed out or returned an invalid result.") from None
        finally:
            await self._release(process)
            if process.stdout:
                process.stdout.close()

    async def synthesize(self, text: str, settings: SpeechSettings, *, output_null: bool = False) -> None:
        process = self._start(SYNTHESIZE, capture=False)
        try:
            payload = json.dumps({"text": text[:450], "voice": settings.voice, "rate": settings.rate,
                                  "volume": settings.volume, "output_null": output_null}).encode("ascii")
            async with asyncio.timeout(35):
                await asyncio.to_thread(process.communicate, payload)
            if process.returncode:
                raise SpeechUnavailable("Windows could not synthesize the response.")
        except TimeoutError:
            raise SpeechUnavailable("Windows speech synthesis timed out.") from None
        finally:
            await self._release(process)

    async def speak_live(self, text: str, settings: SpeechSettings, started: Callable[[], None],
                         *, output_null: bool = False) -> None:
        process = self._start(LIVE_SYNTHESIZE)
        try:
            data = json.dumps({"text": text[:450], "voice": settings.voice, "rate": settings.rate,
                               "volume": settings.volume, "output_null": output_null}).encode("ascii")
            async with asyncio.timeout(35):
                def send() -> None:
                    process.stdin.write(data)
                    process.stdin.close()
                await asyncio.to_thread(send)
                line = await asyncio.to_thread(process.stdout.readline, 128)
                if line.strip() != b"speaking":
                    raise SpeechUnavailable("Windows Live audio did not start.")
                started()
                completed = await asyncio.to_thread(process.stdout.readline, 128)
                if completed.strip() != b"completed" or await asyncio.to_thread(process.wait):
                    raise SpeechUnavailable("Windows Live audio did not complete.")
        except (OSError, TimeoutError):
            raise SpeechUnavailable("Windows Live audio failed.") from None
        finally:
            await self._release(process)
            if process.stdout:
                process.stdout.close()


class WaveCaps(ctypes.Structure):
    _fields_ = [("manufacturer", ctypes.c_ushort), ("product", ctypes.c_ushort),
                ("version", ctypes.c_ulong), ("name", ctypes.c_wchar * 32),
                ("formats", ctypes.c_ulong), ("channels", ctypes.c_ushort), ("reserved", ctypes.c_ushort)]


def microphone_inventory() -> tuple[int, list[str]]:
    wave = ctypes.windll.winmm
    count = wave.waveInGetNumDevs()
    names = []
    for index in range(min(count, 20)):
        caps = WaveCaps()
        if wave.waveInGetDevCapsW(ctypes.c_size_t(index), ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            names.append(caps.name)
    return count, names
