"""Sound for the isometric 0:00-0:30 opening. Writes mix_vo.wav and mix_bed.wav. Timing mirrors scene.html."""
import wave, glob
import numpy as np

SR = 48000; DUR = 30.0; N = int(SR * DUR)
rng = np.random.default_rng(5)
t_all = np.arange(N) / SR
at = lambda t: int(round(t * SR))
T_FREEZE, T_INHALE, T_INHALE_END, T_EXHALE, T_RISE, T_SUP, T_TITLE = 14.0, 16.0, 18.4, 18.6, 19.0, 20.4, 24.0
NCARDS = 22
card_time = lambda k: 1.3 + 12.2 * (k / NCARDS) ** 0.62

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

chaos = np.zeros(N)
# the clock ticks from the first second, speeding up with the day
tk, step = 0.4, 0.5
while tk < T_FREEZE:
    add(chaos, tone(3100, 0.03, 0.0005, 0.004, ((1, 1),)), tk, 0.12); tk += step; step = max(0.16, step * 0.975)
# keyboards, denser as the pile grows
for k in range(700):
    t0 = T_FREEZE * np.sqrt(rng.uniform(0.02, 1))
    n = at(0.03); s = band(rng.standard_normal(n), 1800, 7000) * env(n, 0.001, 0.006)
    add(chaos, norm(s), t0, rng.uniform(0.04, 0.11))
# a card pops for every alert, a little higher each time
scale = [523.25, 587.33, 659.25, 698.46, 783.99, 880.0, 987.77, 1046.5]
for k in range(NCARDS):
    f = scale[k % 8] * (2 ** (k // 8))
    s = tone(f, 0.35, 0.002, 0.07) + tone(f * 1.5, 0.35, 0.002, 0.04) * 0.4
    add(chaos, s, card_time(k), 0.13 if k < 4 else 0.09)
# an unanswered phone from 6 s
c = 6.0
while c < T_FREEZE - 0.5:
    n = at(1.0); tt = np.arange(n) / SR
    ring = (np.sin(2 * np.pi * 440 * tt) + np.sin(2 * np.pi * 480 * tt)) * (0.6 + 0.4 * np.sign(np.sin(2 * np.pi * 20 * tt))) * np.minimum(1, tt / .02) * np.minimum(1, (1 - tt) / .03)
    add(chaos, ring, c, 0.025); c += 2.8
# coins leaking
for k in range(40):
    t0 = 10.8 + k * 0.08 + 0.7
    if t0 > T_FREEZE: break
    add(chaos, tone(2637, 0.25, 0.001, 0.05, ((1, .5), (1.5, .3), (2, .15))), t0, 0.06 * rng.uniform(.6, 1))
# rising drone
dr = sum(np.sin(2 * np.pi * f * t_all + i) * a for i, (f, a) in enumerate([(55, .5), (82.4, .35), (110.5, .2), (164.2, .12)]))
chaos += dr * np.clip(t_all / T_FREEZE, 0, 1) ** 2 * 0.12
# freeze: hard cut
chaos *= np.clip(1 - (t_all - T_FREEZE) / 0.02, 0, 1)

calm = np.zeros(N)
# inhale: the cards are sucked in (rising swell)
n = at(T_INHALE_END - T_INHALE + 0.2); u = np.arange(n) / n
s = norm(band(rng.standard_normal(n), 500, 4000))
add(calm, s * u ** 2 * np.minimum(1, (1 - u) * 20), T_INHALE, 0.55)
# exhale: soft release
n = at(2.6); s = norm(band(rng.standard_normal(n), 200, 1500))
add(calm, s * np.minimum(1, np.arange(n) / at(.1)) * np.exp(-np.arange(n) / at(.9)), T_EXHALE, 0.26)
# the company rises: a low bloom
add(calm, tone(73.4, 2.5, 0.15, 0.9, ((1, 1), (2, .4))), T_RISE, 0.35)
# cases land on the agents: a gentle arpeggio
arp = [659.25, 783.99, 987.77, 1174.66, 1318.5, 987.77, 1174.66, 1567.98]
for k in range(NCARDS):
    tl = T_EXHALE + 0.25 + k * 0.06 + 1.5
    add(calm, tone(arp[k % 8], 0.8, 0.003, 0.22), tl, 0.05)
# agents and suppliers pop in
for i in range(5): add(calm, tone(880 * 1.12 ** i, 0.3, 0.002, 0.06), T_RISE + 0.5 + i * 0.18, 0.08)
for i in range(6): add(calm, tone(587.33 * 1.12 ** i, 0.3, 0.002, 0.06), T_SUP + 0.5 + i * 0.15, 0.06)
# warm pad, breathing with the title
pad = band(sum(np.sin(2 * np.pi * f * t_all + ph) * a for f, a, ph in [(110, .5, 0), (164.81, .35, 1), (220, .3, 2), (277.18, .22, 3), (329.63, .14, 4)]), 20, 1500)
mod = 0.75 + 0.25 * np.sin((t_all - T_TITLE) / 2.5 * 2 * np.pi - np.pi / 2)
calm += pad * np.clip((t_all - 19.2) / 2.5, 0, 1) * mod * 0.11
# a bell for the title
add(calm, tone(880, 3.0, 0.002, 1.1, ((1, 1), (2.76, .3), (5.4, .1))), T_TITLE, 0.12)
# mail plucks
for k in range(24):
    t0 = 21.6 + k * 0.36 + (1.35 if k % 3 == 2 else 0.05)
    add(calm, tone([1318.5, 1174.66, 987.77][k % 3], 0.5, 0.003, 0.12), t0, 0.03)

bed = chaos + calm
VO = [(14.6, "vo/breath.wav"), (25.0, "vo/atem.wav")]
vo = np.zeros(N)
for t0, f in VO:
    w = wave.open(f); a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768
    add(vo, a, t0 - np.argmax(np.abs(a) > 300 / 32768) / SR)
duck = 1 - 0.4 * np.clip(movavg((np.abs(vo) > 0.01).astype(float), at(0.3)) * 3, 0, 1)
def write(name, x):
    x = x / (np.abs(x).max() + 1e-9) * 0.89
    w = wave.open(name, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((x * 32767).astype(np.int16).tobytes()); w.close()
write("mix_bed.wav", bed); write("mix_vo.wav", bed * duck + vo * 0.8)
seg = lambda x, a0, b0: 20 * np.log10(np.sqrt(np.mean((x / np.abs(x).max())[at(a0):at(b0)] ** 2)) + 1e-9)
m = bed * duck + vo * 0.8
print("levels", [round(seg(m, a, b)) for a, b in [(0.5, 6), (8, 14), (14.6, 16), (16, 18.4), (18.6, 22), (25, 29)]])
