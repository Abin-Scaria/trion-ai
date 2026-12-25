"""Bounded, on-device Windows OCR. Frame bytes never reach a file or a command argument."""
import asyncio
import base64
import json
import subprocess
from pathlib import Path

from backend.desktop_actions import system_directory

OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation^1'
} | Select-Object -First 1
function Await-Result($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod(@($type)).Invoke($null, @($op))
    $task.GetAwaiter().GetResult()
}
$bytes = [Convert]::FromBase64String([Console]::In.ReadToEnd())
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer = [Windows.Storage.Streams.DataWriter]::new($stream)
try {
    $writer.WriteBytes($bytes)
    $null = Await-Result ($writer.StoreAsync()) ([UInt32])
    $null = $writer.DetachStream()
    $stream.Seek(0)
    $decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    try {
        $lang = [Windows.Globalization.Language]::new('en-US')
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
        if (!$engine) { Write-Output '{"available":false}'; exit }
        $output = Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @(foreach ($line in ($output.Lines | Select-Object -First 50)) {
            @{words = @(foreach ($word in ($line.Words | Select-Object -First 48)) {
                $box = $word.BoundingRect
                @{text = $word.Text.Substring(0,[Math]::Min(96, $word.Text.Length));
                  x = $box.X; y = $box.Y; width = $box.Width; height = $box.Height}
            })}
        })
        @{available = $true; lines = $lines} | ConvertTo-Json -Compress -Depth 6
    } finally { $bitmap.Dispose() }
} finally { $writer.Dispose(); $stream.Dispose() }
""".replace("IAsyncOperation^1", "IAsyncOperation" + chr(96) + "1")


class OcrUnavailable(Exception):
    pass


async def run_windows_reader(script: str, payload: bytes) -> dict:
    executable = system_directory() / Path("WindowsPowerShell/v1.0/powershell.exe")
    command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        process = subprocess.Popen(
            [str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
            creationflags=0x08000000, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise OcrUnavailable from error
    try:
        async with asyncio.timeout(7):
            stdout, _ = await asyncio.to_thread(process.communicate, payload)
        if process.returncode or len(stdout) > 320_000:
            raise OcrUnavailable
        output = json.loads(stdout)
        if not isinstance(output, dict) or output.get("available") is not True:
            raise OcrUnavailable
        return output
    except (TimeoutError, OSError, ValueError) as error:
        raise OcrUnavailable from error
    finally:
        if process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait)


async def read_frame(frame: bytes) -> dict:
    result = await run_windows_reader(OCR_SCRIPT, base64.b64encode(frame))
    if not isinstance(result.get("lines"), list):
        raise OcrUnavailable
    return result
