# Synthetic English phrase challenge. This script never opens a microphone or speaker.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
function Add-TrionGrammar($engine, $profile) {
    $choices = [System.Speech.Recognition.Choices]::new()
    $choices.Add([string[]]@('Hey Trion', 'Hey Ryan', 'Hey Brian',
        'Hey Orion', 'Hey Troy', 'Hey John', 'Hey there', 'Hi Trion', 'Play Trion', 'Try on'))
    $builder = [System.Speech.Recognition.GrammarBuilder]::new()
    $builder.Culture = $profile.Culture
    $builder.Append($choices)
    $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($builder))
}
$profile = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object {$_.Culture.Name -eq 'en-US'} | Select-Object -First 1
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$cases = @('Hey Trion', 'Hey Ryan', 'Hey Brian', 'Hey Orion', 'Hey Troy', 'Hi Trion', 'Try on', 'Check CPU usage', 'How much storage is available', 'Save everything tonight', 'Hey there', 'It could rain today', 'Hey Tryon', 'Hey train', 'Hey Tron', 'Hey triad', 'Hey lion', 'Hey Zion', 'Hey Tyrone', 'Hey trying', 'Hey drive on', 'Hey triumphant', 'Hello Trion', 'Ready Trion', 'Trion', 'The train is late', 'Hey Ryan call me', 'Could you try on a shirt', 'How is your day going')
$results = @(foreach ($voice in @('Microsoft David Desktop','Microsoft Zira Desktop')) {
    $synth.SelectVoice($voice)
    foreach ($rate in @(-2,0,2)) {
        $synth.Rate = $rate
        foreach ($phrase in $cases) {
            $stream = [IO.MemoryStream]::new()
            $synth.SetOutputToWaveStream($stream)
            $synth.Speak($phrase)
            $synth.SetOutputToNull()
            $stream.Position = 0
            $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($profile)
            Add-TrionGrammar $engine $profile
            $engine.MaxAlternates = 4
            $engine.SetInputToWaveStream($stream)
            $watch = [Diagnostics.Stopwatch]::StartNew()
            $result = $engine.Recognize([TimeSpan]::FromSeconds(4))
            $alternative = $result.Alternates | Where-Object Text -ine 'Hey Trion' |
                Sort-Object Confidence -Descending | Select-Object -First 1
            @{voice=$voice;rate=$rate;phrase=$phrase;result=$result.Text;confidence=[double]$result.Confidence;rival=[double]$alternative.Confidence;ms=$watch.Elapsed.TotalMilliseconds}
            $engine.Dispose()
            $stream.Dispose()
        }
    }
})
$synth.Dispose()

foreach ($threshold in @(0.60, 0.75, 0.84, 0.87)) {
    $accepted = @($results | Where-Object { $_.result -ieq 'Hey Trion' -and
        $_.confidence -ge $threshold -and ($_.confidence - $_.rival) -ge 0.05 })
    [pscustomobject]@{
        ConfidenceFloor = $threshold
        Correct = @($accepted | Where-Object { $_.phrase -eq 'Hey Trion' }).Count
        ExactAttempts = @($results | Where-Object { $_.phrase -eq 'Hey Trion' }).Count
        FalseMatches = @($accepted | Where-Object { $_.phrase -ne 'Hey Trion' }).Count
        OtherAttempts = @($results | Where-Object { $_.phrase -ne 'Hey Trion' }).Count
    }
}
