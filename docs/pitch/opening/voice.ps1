# Scratch voice-over with the Windows voice (only to time the cut; replace with a real recording).
$dir = Join-Path $PSScriptRoot "vo"
New-Item -ItemType Directory -Force $dir | Out-Null
Add-Type -AssemblyName System.Speech
$lines = @{ "breath" = @("Just take a breath.", -4); "atem" = @("We're Atem. We give your team its breath back.", -1) }
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($k in $lines.Keys) {
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $s.SelectVoice("Microsoft David Desktop"); $s.Rate = $lines[$k][1]
  $s.SetOutputToWaveFile("$dir\$k.wav", $fmt); $s.Speak($lines[$k][0]); $s.Dispose()
}
