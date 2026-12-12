"""Soundtrack for story.html. Reads story_<part>.events.json and the voice lines in vo_story/, writes story_<part>.wav.

  python story_audio.py open|close

A line recorded by us (vo_story/own/<id>.wav, .m4a, .mp3 ...) replaces the generated one of the same id.
Needs numpy and ffmpeg (only for our own recordings).
"""
import json, subprocess, sys, wave
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
PART = sys.argv[1]
EV = json.loads((HERE / f"story_{PART}.events.json").read_text())
T, EVENTS = EV["times"], EV["events"]
SR = 48000; DUR = T["DUR"]; N = int(SR * DUR)
rng = np.random.default_rng(7)
t_all = np.arange(N) / SR
at = lambda t: int(round(t * SR))
ev = lambda kind: [e for e in EVENTS if e[1] == kind]


def add(buf, sig, t0, gain=1.0):
    i = at(t0)
    if i < 0: sig, i = sig[-i:], 0
    j = min(len(buf), i + len(sig))
    if j > i: buf[i:j] += sig[: j - i] * gain
def band(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR); X[(f < lo) | (f > hi)] = 0; return np.fft.irfft(X, len(x))
def env(n, a, d):
    tt = np.arange(n) / SR
    return np.minimum(1, tt / max(a, 1e-4)) * np.exp(-np.maximum(0, tt - a) / d)
def norm(x): return x / (np.abs(x).max() + 1e-9)
def tone(f, dur, a=0.004, d=0.2, harm=((1, 1), (2, .3), (3, .1))):
    n = at(dur); tt = np.arange(n) / SR
    return sum(np.sin(2 * np.pi * f * m * tt) * w for m, w in harm) * env(n, a, d)
def pluck(f, dur=0.9, damp=0.996):
    """Karplus-Strong: a small plucked string."""
    n = at(dur); p = int(SR / f); buf = rng.uniform(-1, 1, p); out = np.zeros(n)
    for i in range(n):
        out[i] = buf[i % p]; buf[i % p] = damp * 0.5 * (buf[i % p] + buf[(i + 1) % p])
    return norm(out) * env(n, 0.002, dur / 2.5)
def whoosh(dur, lo=600, hi=5000):
    n = at(dur); u = np.arange(n) / n
    return norm(band(rng.standard_normal(n), lo, hi)) * np.sin(np.pi * u) ** 2
def slap():
    n = at(0.12); return norm(band(rng.standard_normal(n), 300, 3500)) * env(n, 0.001, 0.025)
def chirp(f0, f1, dur):
    n = at(dur); tt = np.arange(n) / SR; f = np.linspace(f0, f1, n)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.sin(np.pi * tt / dur) ** 2
def movavg(x, n):
    c = np.cumsum(np.concatenate([np.zeros(1), x])); y = (c[n:] - c[:-n]) / n
    pad = len(x) - len(y); return np.concatenate([np.full(pad // 2, y[0]), y, np.full(pad - pad // 2, y[-1])])
def read(path):
    if path.suffix.lower() != ".wav" or "own" in path.parts:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.int16).astype(float) / 32768
    w = wave.open(str(path)); return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768


bed = np.zeros(N)
# room tone and a far street
bed += band(rng.standard_normal(N), 60, 400) * 0.010
# birds in the morning (both parts start in the morning)
for k in range(7):
    t0 = 0.3 + k * 0.75 + rng.uniform(0, 0.4)
    for j in range(rng.integers(2, 4)):
        add(bed, chirp(rng.uniform(3200, 4200), rng.uniform(4500, 5600), 0.09), t0 + j * 0.13, 0.025)

# a small, happy pluck motif: C E G A, G E
MOTIF = [261.63, 329.63, 392.0, 440.0, 392.0, 329.63]
def motif(t_from, t_to, gain, step=0.32, sad=False):
    i, tt = 0, t_from
    while tt < t_to:
        f = MOTIF[i % len(MOTIF)] * (0.944 if sad and i % 3 == 1 else 1)  # a flat third when it goes wrong
        add(bed, pluck(f * 2), tt, gain); i += 1; tt += step

if PART == "open":
    motif(0.2, T["CHECK"] + 1.5, 0.05)
    motif(T["CHECK"] + 1.5, 11.0, 0.035, step=0.34, sad=True)
    # typing while he checks
    for k in range(int((T["DESPAIR"] - T["CHECK"]) * 14)):
        t0 = T["CHECK"] + rng.uniform(0, T["DESPAIR"] - T["CHECK"])
        n = at(0.03); add(bed, norm(band(rng.standard_normal(n), 1800, 7000) * env(n, 0.001, 0.006)), t0, rng.uniform(0.03, 0.07))
    # the clock: a tick that speeds up with the day
    tk, step = T["CHECK"], 0.5
    while tk < T["FREEZE"]:
        add(bed, tone(3100, 0.03, 0.0005, 0.004, ((1, 1),)), tk, 0.09); tk += step; step = max(0.12, step * 0.965)
    # each problem: a pop (rising), a whoosh, and a slap when it's pinned to the wall
    scale = [392.0, 440.0, 493.88, 523.25, 587.33, 659.25, 698.46, 783.99]
    for i, (t0, _, p) in enumerate(ev("card")):
        f = scale[i % 8] * (2 ** (i // 8))
        g = 0.16 if p["hero"] else 0.08
        add(bed, tone(f, 0.35, 0.002, 0.07) + tone(f * 1.5, 0.35, 0.002, 0.04) * 0.4, t0, g)
        add(bed, whoosh(0.4), t0, 0.05 if p["hero"] else 0.03)
    for t0, _, p in ev("pin"): add(bed, slap(), t0, 0.14 if p["hero"] else 0.07)
    # a low "dun" under each hero card
    for t0, _, p in ev("card"):
        if p["hero"]: add(bed, tone(73.4, 1.2, 0.01, 0.4, ((1, 1), (2, .5))), t0 + 0.4, 0.22)
    # the phone that nobody picks up
    c = T["RUSH"]
    while c < T["FREEZE"] - 0.4:
        n = at(1.0); tt = np.arange(n) / SR
        ring = (np.sin(2 * np.pi * 440 * tt) + np.sin(2 * np.pi * 480 * tt)) * (0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 20 * tt))) * np.minimum(1, tt / .02) * np.minimum(1, (1 - tt) / .03)
        add(bed, ring, c, 0.025); c += 1.6
    # the poster gives: a creak and a thump
    for t0, _, _ in ev("creak"):
        n = at(0.5); tt = np.arange(n) / SR
        add(bed, norm(np.sin(2 * np.pi * np.cumsum(np.linspace(380, 220, n) * (1 + 0.08 * np.sign(np.sin(2 * np.pi * 30 * tt)))) / SR)) * env(n, 0.02, 0.2), t0, 0.06)
        add(bed, tone(90, 0.3, 0.002, 0.06, ((1, 1),)), t0 + 0.35, 0.3)
    # the mug breaks
    for t0, _, _ in ev("crash"):
        for k in range(5):
            n = at(0.25); add(bed, norm(band(rng.standard_normal(n), 2500, 9000)) * env(n, 0.001, 0.04), t0 + k * 0.035 + rng.uniform(0, 0.02), 0.22 / (1 + k * 0.5))
        for f in (2900, 3700, 4500): add(bed, tone(f, 0.4, 0.001, 0.08, ((1, 1),)), t0 + rng.uniform(0, 0.08), 0.04)
    # fire: a crackle that grows until the freeze
    for t0, _, _ in ev("fire"):
        roar = band(rng.standard_normal(N), 80, 900) * np.clip((t_all - t0) / 1.2, 0, 1) * 0.05
        bed += roar
        for k in range(160):
            tc = t0 + rng.uniform(0, max(0.1, T["FREEZE"] - t0))
            n = at(0.012); add(bed, norm(band(rng.standard_normal(n), 1500, 8000)) * env(n, 0.0005, 0.003), tc, rng.uniform(0.04, 0.12) * np.clip((tc - t0) / 1.2, 0.2, 1))
    # stress: a drone that rises until the freeze
    dr = sum(np.sin(2 * np.pi * f * t_all + i) * a for i, (f, a) in enumerate([(55, .5), (82.4, .35), (110.5, .2), (164.2, .12)]))
    bed += dr * np.clip((t_all - 8) / (T["FREEZE"] - 8), 0, 1) ** 2 * 0.14
    # freeze: everything stops at once, with a tape-stop thud
    bed *= np.clip(1 - (t_all - T["FREEZE"]) / 0.02, 0, 1)
    n = at(0.6); tt = np.arange(n) / SR
    add(bed, np.sin(2 * np.pi * np.cumsum(np.linspace(140, 30, n)) / SR) * env(n, 0.002, 0.2), T["FREEZE"], 0.5)
    # quiet after: just the room, a heartbeat, then the breath
    bed += band(rng.standard_normal(N), 60, 300) * 0.006 * (t_all > T["FREEZE"])
    for k in range(4):
        hb = T["FREEZE"] + 0.5 + k * 0.9
        add(bed, tone(52, 0.25, 0.005, 0.07, ((1, 1),)), hb, 0.35); add(bed, tone(48, 0.25, 0.005, 0.07, ((1, 1),)), hb + 0.22, 0.25)
    n = at(1.5); u = np.arange(n) / n
    add(bed, norm(band(rng.standard_normal(n), 500, 4000)) * u ** 2 * np.minimum(1, (1 - u) * 20), T["INHALE"], 0.4)
    n = at(2.2); s = norm(band(rng.standard_normal(n), 200, 1500))
    add(bed, s * np.minimum(1, np.arange(n) / at(.1)) * np.exp(-np.arange(n) / at(.8)), T["INHALE"] + 1.55, 0.22)
    # and a warm pad opening into the white
    pad = band(sum(np.sin(2 * np.pi * f * t_all + ph) * a for f, a, ph in [(110, .5, 0), (164.81, .35, 1), (220, .3, 2), (277.18, .22, 3), (329.63, .14, 4)]), 20, 1500)
    bed += pad * np.clip((t_all - T["INHALE"] - 0.8) / 1.5, 0, 1) * 0.09
else:
    motif(0.2, T["PARTY"], 0.05)
    # each handled card: a bright little chime, rising
    for i, (t0, _, _) in enumerate(ev("done")):
        f = [659.25, 783.99, 987.77, 1174.66][i % 4]
        add(bed, tone(f, 0.8, 0.003, 0.22), t0, 0.07); add(bed, tone(f * 2, 0.5, 0.003, 0.1), t0, 0.02)
        add(bed, whoosh(0.5, 1500, 7000), t0 + 0.7, 0.025)
    # the party: a pop, a party horn, a crowd of tiny bells (the confetti)
    for t0, _, _ in ev("party"):
        n = at(0.15); add(bed, norm(band(rng.standard_normal(n), 200, 3000)) * env(n, 0.001, 0.03), t0 - 0.05, 0.3)
        n = at(0.9); tt = np.arange(n) / SR; f = 420 + 120 * np.minimum(1, tt / 0.15)
        horn = np.sign(np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.minimum(1, tt / 0.02) * np.clip((0.9 - tt) / 0.2, 0, 1)
        add(bed, band(horn, 200, 3000), t0 + 0.05, 0.05)
        for k in range(40): add(bed, tone(rng.uniform(2500, 5000), 0.15, 0.001, 0.04, ((1, 1),)), t0 + rng.uniform(0, 1.6), 0.015)
        motif(t0, t0 + 1.6, 0.06, step=0.12)
    # heads bump: a cartoon boing
    for t0, _, _ in ev("bump"):
        n = at(0.6); tt = np.arange(n) / SR
        add(bed, np.sin(2 * np.pi * np.cumsum(220 + 90 * np.sin(2 * np.pi * 9 * tt) * np.exp(-tt * 5)) / SR) * env(n, 0.003, 0.18), t0, 0.18)
        n = at(0.15); add(bed, norm(band(rng.standard_normal(n), 200, 3000)) * env(n, 0.001, 0.03), t0 + 0.05, 0.2)
        for k in range(30): add(bed, tone(rng.uniform(2500, 5000), 0.15, 0.001, 0.04, ((1, 1),)), t0 + rng.uniform(0, 1.2), 0.012)
    # out of the office into the name: a warm pad, a bell on the title
    pad = band(sum(np.sin(2 * np.pi * f * t_all + ph) * a for f, a, ph in [(130.81, .5, 0), (196.0, .35, 1), (261.63, .3, 2), (329.63, .22, 3), (392.0, .14, 4)]), 20, 1500)
    bed += pad * np.clip((t_all - T["OUT0"]) / 2.0, 0, 1) * np.clip((DUR - t_all) / 1.5, 0, 1) * 0.10
    add(bed, tone(880, 3.0, 0.002, 1.1, ((1, 1), (2.76, .3), (5.4, .1))), T["TITLE"], 0.10)
    motif(T["TITLE"] + 0.3, DUR - 1.0, 0.03, step=0.4)

# the voices, each line at its time (our own recording wins over the generated one)
vo = np.zeros(N)
for t0, _, p in ev("say"):
    own = sorted((HERE / "vo_story" / "own").glob(f"{p['id']}.*")) if (HERE / "vo_story" / "own").exists() else []
    path = own[0] if own else HERE / "vo_story" / f"{p['id']}.wav"
    if not path.exists():
        print("missing", path.name); continue
    a = read(path)
    a = a[np.argmax(np.abs(a) > 0.01):]
    add(vo, a, t0 + 0.05, 0.9)
duck = 1 - 0.5 * np.clip(movavg((np.abs(vo) > 0.01).astype(float), at(0.3)) * 3, 0, 1)
mix = bed * duck + vo
mix *= np.clip(t_all / 0.15, 0, 1) * np.clip((DUR - t_all) / 0.3, 0, 1)
mix = mix / (np.abs(mix).max() + 1e-9) * 0.89
w = wave.open(str(HERE / f"story_{PART}.wav"), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
w.writeframes((mix * 32767).astype(np.int16).tobytes()); w.close()
print(f"story_{PART}.wav  {DUR} s")
