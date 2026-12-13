"""Voice for the 1-minute Langfuse challenge film: python voice.py -> out/lf.mp3"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "voice"))
from elevenlabs import env, speak  # noqa: E402

TEXT = (HERE / "script.txt").read_text().strip()
(HERE / "out" / "lf.mp3").write_bytes(speak(TEXT, env("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL"), "mp3_44100_128"))
print("out/lf.mp3")
