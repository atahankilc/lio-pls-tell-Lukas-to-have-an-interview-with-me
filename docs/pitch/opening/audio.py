"""Sound for the 0:00-0:30 opening. Reads events.json (node render.js events), writes mix_vo.wav and mix_bed.wav."""
import json, wave
import numpy as np

SR = 48000; DUR = 30.0; N = int(SR * DUR)
rng = np.random.default_rng(5)
t_all = np.arange(N) / SR
at = lambda t: int(round(t * SR))
EV = json.load(open("events.json"))
T = EV["times"]; EVENTS = EV["events"]
T_SLUMP, T_FREEZE, T_INHALE, T_INHALE_END = T["T_SLUMP"], T["T_FREEZE"], T["T_INHALE"], T["T_INHALE_END"]
T_UNFOLD0, T_UNFOLD1, T_TITLE, T_LEAK = T["T_UNFOLD0"], T["T_UNFOLD1"], T["T_TITLE"], T["T_LEAK"]
ev = lambda kind: [e for e in EVENTS if e[1] == kind]

def add(buf, sig, t0, gain=1.0):
    i = at(t0)
    if i < 0: sig, i = sig[-i:], 0
    j = min(N, i + len(sig))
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
def movavg(x, n):
    c = np.cumsum(np.concatenate([np.zeros(1), x])); y = (c[n:] - c[:-n]) / n
    pad = len(x) - len(y); return np.concatenate([np.full(pad // 2, y[0]), y, np.full(pad - pad // 2, y[-1])])
def mumble(dur, f0):
    """A few syllables of wordless speech: a buzzy source with a moving pitch, formant-ish band, syllable envelope."""
    n = at(dur); tt = np.arange(n) / SR
    pitch = f0 * (1 + 0.12 * np.sin(2 * np.pi * rng.uniform(1.5, 3) * tt + rng.uniform(0, 6)) - 0.1 * tt / dur)
    ph = 2 * np.pi * np.cumsum(pitch) / SR
    src = sum(np.sin(ph * m) / m for m in range(1, 12))
    syl = np.clip(np.sin(2 * np.pi * rng.uniform(4.5, 6.5) * tt + rng.uniform(0, 3)), 0, 1) ** 0.6
    return norm(band(src, 250, 2800)) * syl * np.minimum(1, tt / 0.03) * np.minimum(1, (dur - tt) / 0.08)
def whoosh(dur, lo=700, hi=5000):
    n = at(dur); u = np.arange(n) / n
    return norm(band(rng.standard_normal(n), lo, hi)) * np.sin(np.pi * u) ** 2
def slap():
    n = at(0.12); return norm(band(rng.standard_normal(n), 300, 3500)) * env(n, 0.001, 0.025)

chaos = np.zeros(N)
# a room full of people: a murmur that thickens through the day
for k in range(60):
    t0 = rng.uniform(0, T_FREEZE)
    add(chaos, mumble(rng.uniform(0.6, 1.4), rng.uniform(110, 230)), t0, 0.008 + 0.016 * t0 / T_FREEZE)
# the clock speeds up with the day
tk, step = 0.4, 0.5
while tk < T_FREEZE:
    add(chaos, tone(3100, 0.03, 0.0005, 0.004, ((1, 1),)), tk, 0.1); tk += step; step = max(0.16, step * 0.975)
# keyboards
for k in range(600):
    t0 = T_FREEZE * np.sqrt(rng.uniform(0.02, 1))
    n = at(0.03); s = band(rng.standard_normal(n), 1800, 7000) * env(n, 0.001, 0.006)
    add(chaos, norm(s), t0, rng.uniform(0.03, 0.08))
# a problem lands on someone: a pop, higher for each new one
scale = [523.25, 587.33, 659.25, 698.46, 783.99, 880.0, 987.77, 1046.5]
for i, (t0, _, ci) in enumerate(ev("drop")):
    f = scale[i % 8] * (2 ** (i // 8))
    add(chaos, tone(f, 0.35, 0.002, 0.07) + tone(f * 1.5, 0.35, 0.002, 0.04) * 0.4, t0, 0.12)
# it gets thrown to the next person, and in the end onto the lead's desk
for t0, _, _ in ev("throw"): add(chaos, whoosh(0.45), t0, 0.06)
for t0, _, _ in ev("land"): add(chaos, slap(), t0, 0.14)
# what they say as they pass it on (scratch voices from voice.ps1, pitch shifted per person)
def read(f):
    w = wave.open(f); return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768
def shift(a, p):  # resample: higher and a little shorter when p > 1
    return np.interp(np.arange(0, len(a) - 1, p), np.arange(len(a)), a)
lines = np.zeros(N)
for t0, _, d in ev("say"):
    a = shift(read(f"vo/say_{d['id']}.wav"), d["pitch"])
    a = a[np.argmax(np.abs(a) > 300 / 32768):]
    add(lines, a, t0, 0.85 if d["main"] else 0.6)
# phones nobody picks up
c = 3.0
while c < T_FREEZE - 0.5:
    n = at(1.0); tt = np.arange(n) / SR
    ring = (np.sin(2 * np.pi * 440 * tt) + np.sin(2 * np.pi * 480 * tt)) * (0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 20 * tt))) * np.minimum(1, tt / .02) * np.minimum(1, (1 - tt) / .03)
    add(chaos, ring, c, 0.02); c += 2.6
# coins leaking off her desk
for k in range(50):
    t0 = T_LEAK + k * 0.07 + 0.6
    if t0 > T_FREEZE: break
    add(chaos, tone(2637, 0.25, 0.001, 0.05, ((1, .5), (1.5, .3), (2, .15))), t0, 0.05 * rng.uniform(.6, 1))
# rising drone
dr = sum(np.sin(2 * np.pi * f * t_all + i) * a for i, (f, a) in enumerate([(55, .5), (82.4, .35), (110.5, .2), (164.2, .12)]))
chaos += dr * np.clip(t_all / T_FREEZE, 0, 1) ** 2 * 0.12
# the lead sighs: once at the first problem, then deeply when she gives in
for t0, _, big in ev("sigh"):
    n = at(0.5 + 0.7 * big); u = np.arange(n) / n
    s = norm(band(rng.standard_normal(n), 250, 1800)) * np.minimum(1, u * 8) * (1 - u) ** 1.5
    add(chaos, s, t0, 0.3 * big)
    if big >= 1:
        m = at(0.45); add(chaos, norm(band(rng.standard_normal(m), 30, 400)) * env(m, 0.002, 0.08), t0 - 0.05, 0.35)
# the speech sits on top: everything else ducks under it
chaos *= 1 - 0.45 * np.clip(movavg((np.abs(lines) > 0.02).astype(float), at(0.25)) * 3, 0, 1)
chaos += lines
# freeze: hard cut
chaos *= np.clip(1 - (t_all - T_FREEZE) / 0.02, 0, 1)

calm = np.zeros(N)
# the inhale
n = at(T_INHALE_END - T_INHALE + 0.2); u = np.arange(n) / n
add(calm, norm(band(rng.standard_normal(n), 500, 4000)) * u ** 2 * np.minimum(1, (1 - u) * 20), T_INHALE, 0.55)
# the exhale, as the screen opens up
n = at(2.6); s = norm(band(rng.standard_normal(n), 200, 1500))
add(calm, s * np.minimum(1, np.arange(n) / at(.1)) * np.exp(-np.arange(n) / at(.9)), T_INHALE_END + 0.1, 0.26)
# inside Atem: a low bloom
add(calm, tone(73.4, 2.5, 0.15, 0.9, ((1, 1), (2, .4))), T_UNFOLD1, 0.35)
# the cases land on the agents: a gentle arpeggio
arp = [659.25, 783.99, 987.77, 1174.66, 1318.5, 987.77, 1174.66, 1567.98]
for i, (t0, _, _) in enumerate(ev("case")): add(calm, tone(arp[i % 8], 0.8, 0.003, 0.22), t0, 0.06)
# warm pad, breathing with the title
pad = band(sum(np.sin(2 * np.pi * f * t_all + ph) * a for f, a, ph in [(110, .5, 0), (164.81, .35, 1), (220, .3, 2), (277.18, .22, 3), (329.63, .14, 4)]), 20, 1500)
mod = 0.75 + 0.25 * np.sin((t_all - T_TITLE) / 2.5 * 2 * np.pi - np.pi / 2)
calm += pad * np.clip((t_all - T_UNFOLD0) / 2.5, 0, 1) * mod * 0.11
# a bell for the title
add(calm, tone(880, 3.0, 0.002, 1.1, ((1, 1), (2.76, .3), (5.4, .1))), T_TITLE, 0.12)
# mail going out and coming back
for i, (t0, _, _) in enumerate(ev("mail")): add(calm, tone([1318.5, 1174.66, 987.77][i % 3], 0.5, 0.003, 0.12), t0, 0.03)

bed = chaos + calm
VO = [(T["VO"][0], "vo/breath.wav"), (T["VO"][1], "vo/atem.wav")]
vo = np.zeros(N)
for t0, f in VO:
    a = read(f)
    add(vo, a, t0 - np.argmax(np.abs(a) > 300 / 32768) / SR)
duck = 1 - 0.4 * np.clip(movavg((np.abs(vo) > 0.01).astype(float), at(0.3)) * 3, 0, 1)
def write(name, x):
    x = x / (np.abs(x).max() + 1e-9) * 0.89
    w = wave.open(name, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((x * 32767).astype(np.int16).tobytes()); w.close()
write("mix_bed.wav", bed); write("mix_vo.wav", bed * duck + vo * 0.8)
seg = lambda x, a0, b0: 20 * np.log10(np.sqrt(np.mean((x / np.abs(x).max())[at(a0):at(b0)] ** 2)) + 1e-9)
m = bed * duck + vo * 0.8
print("levels", [round(seg(m, a, b)) for a, b in [(0.8, 7.5), (7.6, 13), (14.3, 15.6), (15.6, 17.8), (18, 22), (25, 29)]])
