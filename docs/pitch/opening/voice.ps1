# Scratch voices with the Windows voices (only to time the cut; replace with real recordings).
# The office lines come from events.json (node render.js events): Zira for "f", David for "m"; audio.py shifts the pitch per person.
$dir = Join-Path $PSScriptRoot "vo"
New-Item -ItemType Directory -Force $dir | Out-Null
Add-Type -AssemblyName System.Speech
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
function Save-Line($file, $text, $voice, $rate) {
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $s.SelectVoice($voice); $s.Rate = $rate
  $s.SetOutputToWaveFile("$dir\$file.wav", $fmt); $s.Speak($text); $s.Dispose()
}
Save-Line "breath" "Just take a breath." "Microsoft David Desktop" -4
Save-Line "atem" "We're Atem. We give your team its breath back." "Microsoft David Desktop" -1
$ev = Get-Content (Join-Path $PSScriptRoot "events.json") -Raw | ConvertFrom-Json
foreach ($e in $ev.events) {
  if ($e[1] -ne "say") { continue }
  $p = $e[2]
  $voice = if ($p.voice -eq "f") { "Microsoft Zira Desktop" } else { "Microsoft David Desktop" }
  $rate = if ($p.main) { 1 } else { 3 }
  Save-Line ("say_" + $p.id) $p.text $voice $rate
}
