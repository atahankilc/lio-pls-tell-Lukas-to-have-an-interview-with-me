"""Voice for the pitch film with ElevenLabs.

  python elevenlabs.py voices            list the voices on the account (name, id)
  python elevenlabs.py pitch             one MP3 per section of ../pitch-script.md into out/, with timings
  python elevenlabs.py pitch --only 3    just one section
  python elevenlabs.py opening           the opening's narrator and office lines as 48 kHz WAV into ../opening/vo/
                                         (replaces voice.ps1; audio.py reads them as before)

Reads ELEVENLABS_API_KEY from the environment or the repo's .env (never printed). Voices and model:
ELEVENLABS_VOICE_ID (narrator, default Sarah), ELEVENLABS_VOICE_F / ELEVENLABS_VOICE_M (office voices, default: the narrator),
ELEVENLABS_MODEL (default eleven_v4). Every call spends ElevenLabs credits.
"""
import json, os, re, subprocess, sys, urllib.request, wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SCRIPT = HERE.parent / "pitch-script.md"
OPENING = HERE.parent / "opening"
API = "https://api.elevenlabs.io/v1"


def env(name, default=None):
    if name in os.environ:
        return os.environ[name]
    dotenv = REPO / ".env"
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    return default


def call(path, body=None, query=""):
    key = env("ELEVENLABS_API_KEY")
    if not key:
        sys.exit("ELEVENLABS_API_KEY is not set (environment or .env).")
    req = urllib.request.Request(
        f"{API}{path}{query}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"xi-api-key": key, "Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"ElevenLabs {e.code}: {e.read().decode(errors='replace')[:400]}")


def speak(text, voice, fmt):
    body = {"text": text, "model_id": env("ELEVENLABS_MODEL", "eleven_v4")}
    return call(f"/text-to-speech/{voice}", body, f"?output_format={fmt}")


def narrator():
    v = env("ELEVENLABS_VOICE_ID") or "EXAVITQu4vr4xnSDxMaL"  # Sarah (premade, female)
    if not v:
        sys.exit("Set ELEVENLABS_VOICE_ID (python elevenlabs.py voices lists them).")
    return v


def sections():
    """Voice lines ('> ...') of each numbered section, joined into paragraphs."""
    out, cur, para = [], None, []
    for line in SCRIPT.read_text().splitlines():
        m = re.match(r"## (\d+)\. (.+?) \((\d+:\d\d)–(\d+:\d\d)\)", line)
        if m:
            cur = {"n": m[1], "title": m[2], "start": m[3], "end": m[4], "paras": []}
            out.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith(">") and line.lstrip("> ").strip():
            para.append(line.lstrip("> ").strip())
        elif para:
            cur["paras"].append(re.sub(r"\[([^\]]*)\]", r"\1", " ".join(p for p in para if p)))
            para = []
    return [s for s in out if s["paras"]]


def secs(mmss):
    m, s = mmss.split(":")
    return int(m) * 60 + int(s)


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def cmd_voices():
    data = json.loads(call("/voices"))
    for v in data.get("voices", []):
        labels = ", ".join(f"{k}: {x}" for k, x in (v.get("labels") or {}).items())
        print(f"{v['voice_id']}  {v['name']}  ({labels})")


def cmd_pitch(only=None):
    voice = narrator()
    (HERE / "out").mkdir(exist_ok=True)
    total = 0.0
    for s in sections():
        if only and s["n"] != only:
            continue
        text = "\n\n".join(s["paras"])
        path = HERE / "out" / f"{int(s['n']):02d}.mp3"
        path.write_bytes(speak(text, voice, "mp3_44100_128"))
        d = duration(path)
        total += d
        slot = secs(s["end"]) - secs(s["start"])
        flag = "  OVER" if d > slot else ""
        print(f"{s['n']}. {s['title']}: {d:5.1f} s spoken, slot {slot} s{flag}  -> {path.name}")
    print(f"total spoken: {total:.1f} s")


def save_wav(path, pcm, rate=48000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm)


def cmd_opening():
    voice = narrator()
    vo = OPENING / "vo"
    vo.mkdir(exist_ok=True)
    lines = [("breath", "Just take a breath.", voice), ("atem", "We're Atem. We give your team its breath back.", voice)]
    events = OPENING / "events.json"
    if events.exists():
        for e in json.loads(events.read_text())["events"]:
            if e[1] != "say":
                continue
            p = e[2]
            v = env("ELEVENLABS_VOICE_F" if p.get("voice") == "f" else "ELEVENLABS_VOICE_M", voice)
            lines.append((f"say_{p['id']}", p["text"], v))
    else:
        print("events.json missing (node render.js events): only the narrator lines.")
    for name, text, v in lines:
        save_wav(vo / f"{name}.wav", speak(text, v, "pcm_48000"))
        print(f"vo/{name}.wav  {text}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or args[0] not in ("voices", "pitch", "opening"):
        sys.exit(__doc__)
    if args[0] == "voices":
        cmd_voices()
    elif args[0] == "pitch":
        cmd_pitch(args[2] if len(args) > 2 and args[1] == "--only" else None)
    else:
        cmd_opening()
