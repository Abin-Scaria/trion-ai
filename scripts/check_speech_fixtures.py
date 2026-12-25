"""Compare identical, in-memory Windows voices with and without the telemetry grammar.

Run as python -m scripts.check_speech_fixtures on Windows. No microphone, speaker,
model download or audio file. This characterizes synthetic inputs only.
"""
import base64
import json
import statistics
import subprocess
from collections import defaultdict

from backend.assistant_tools import classify
from backend.desktop_actions import system_directory
from backend.windows_speech import PREFIX, TELEMETRY_GRAMMAR, accepted_transcript

FIXTURES = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$task = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq ('IAsyncOperation' + [char]96 + '1')
} | Select-Object -First 1
$await = $task.MakeGenericMethod(@([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]))
$profile = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object { $_.Culture.Name -eq 'en-US' } | Select-Object -First 1
if (!$profile) { throw 'An en-US System.Speech recognizer is required.' }
$synth = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
$cases = @{
    cpu = @('Check my CPU', 'What is my CPU usage', 'Tell me my current CPU usage')
    memory = @('Check my RAM', 'How much RAM is available', 'How much memory am I using')
    other = @('When', 'Check my schedule', 'How much rain is expected',
              'Thank you very much', 'What is the time', 'Show me the menu')
}
try {
    foreach ($voice in [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices) {
        if ($voice.Language -notin @('en-US', 'en-IN')) { continue }
        $synth.Voice = $voice
        foreach ($rate in @(1.0, 1.2)) {
            $synth.Options.SpeakingRate = $rate
            foreach ($scope in $cases.Keys) {
                foreach ($phrase in $cases[$scope]) {
                    $op = $synth.SynthesizeTextToStreamAsync($phrase)
                    $speech = $await.Invoke($null, @($op)).GetAwaiter().GetResult()
                    $wave = [IO.MemoryStream]::new()
                    try {
                        $stream = [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($speech)
                        $stream.CopyTo($wave)
                        $stream.Dispose()
                        $bytes = $wave.ToArray()
                    } finally { $wave.Dispose(); $speech.Dispose() }
                    foreach ($mixed in @($false, $true)) {
                        $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($profile)
                        $audio = [IO.MemoryStream]::new($bytes)
                        try {
                            $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
                            if ($mixed) {
""" + TELEMETRY_GRAMMAR + r"""
                            }
                            $engine.SetInputToWaveStream($audio)
                            $timer = [Diagnostics.Stopwatch]::StartNew()
                            $result = $engine.Recognize([TimeSpan]::FromSeconds(5))
                            @{locale=$voice.Language; mixed=$mixed; scope=$scope; phrase=$phrase;
                              ms=$timer.ElapsedMilliseconds; text=$result.Text; confidence=[double]$result.Confidence
                            } | ConvertTo-Json -Compress
                        } finally { $engine.Dispose(); $audio.Dispose() }
                    }
                }
            }
        }
    }
} finally { $synth.Dispose() }
"""


def main() -> None:
    executable = system_directory() / "WindowsPowerShell/v1.0/powershell.exe"
    script = base64.b64encode((PREFIX + FIXTURES).encode("utf-16-le")).decode("ascii")
    output = subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=360, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if output.returncode or not output.stdout:
        raise SystemExit("Windows did not complete the fixture run.")
    groups = defaultdict(list)
    for line in output.stdout.splitlines():
        row = json.loads(line)
        groups[row["locale"], row["mixed"]].append(row)
    for (locale, mixed), rows in sorted(groups.items()):
        questions = exact = correct = controls = false_routes = 0
        for row in rows:
            text = accepted_transcript(row["text"] or "", row["confidence"])
            intent = classify(text, None) if text else None
            if row["scope"] == "other":
                controls += 1
                false_routes += int(intent is not None)
            else:
                questions += 1
                exact += int(bool(text) and text.casefold().rstrip(".?!") == row["phrase"].casefold())
                correct += int(intent is not None and intent.scope == row["scope"])
        print(locale, "mixed" if mixed else "dictation", f"exact={exact}/{questions}",
              f"correct_scope={correct}/{questions}", f"control_routes={false_routes}/{controls}",
              f"median_recognize_ms={statistics.median(r['ms'] for r in rows)}")


if __name__ == "__main__":
    main()
