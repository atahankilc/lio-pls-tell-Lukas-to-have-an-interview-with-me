"""Voices for story.html with ElevenLabs: one 48 kHz WAV per spoken line into vo_story/.

  python story_voice.py open|close         (after: node render_story.js events <part>)

Melike, Atahan and the narrator get different voices (STORY_VOICE_M, STORY_VOICE_A, ELEVENLABS_VOICE_ID override
them). To use our own voices instead, record a line and drop it in vo_story/own/<id>.wav (any format ffmpeg
reads): story_audio.py prefers it over the generated one. Every call spends ElevenLabs credits.
"""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "voice"))
from elevenlabs import env, speak, save_wav  # noqa: E402

VOICES = {
    "m": env("STORY_VOICE_M", "cgSgspJ2msm6clMCkdW9"),   # Jessica: playful, bright
    "a": env("STORY_VOICE_A", "bIHbv24MWmeRgasZH58o"),   # Will: relaxed optimist
    "n": env("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL"),  # Sarah, the film's narrator
}
part = sys.argv[1]
out = HERE / "vo_story"; out.mkdir(exist_ok=True)
for t, kind, p in json.loads((HERE / f"story_{part}.events.json").read_text())["events"]:
    if kind != "say":
        continue
    path = out / f"{p['id']}.wav"
    if path.exists() and "--force" not in sys.argv:
        print(f"keep {path.name}"); continue
    save_wav(path, speak(p["text"], VOICES[p["who"]], "pcm_48000"))
    print(f"{path.name}  {p['who']}  {p['text']}")
