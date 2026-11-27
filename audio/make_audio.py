import numpy as np, wave
from scipy.signal import fftconvolve, butter, sosfilt
SR = 44100; DUR = 71.0
N = int(SR * DUR)
rng = np.random.default_rng(3650)
NOTE = {n: i for i, n in enumerate(["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"])}
def f(name):
    n, o = name[:-1], int(name[-1]); return 440 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)
def piano(freq, dur, vel):
    L = int(SR * (dur + 2.5)); t = np.arange(L) / SR
    out = np.zeros(L); B = 0.0004
    for h in range(1, 13):
        fh = freq * h * np.sqrt(1 + B * h * h)
        if fh > SR / 2.2: break
        amp = (1 / h ** 1.1) * (vel ** (0.6 + 0.08 * h))
        dec = (0.9 + 0.35 * h) * (freq / 260) ** 0.5
        out += amp * np.sin(2 * np.pi * fh * t + rng.uniform(0, 6.28)) * (0.75 * np.exp(-t * dec) + 0.25 * np.exp(-t * dec * 0.18))
    att = np.minimum(1, t / 0.004)
    rel = np.where(t < dur, 1, np.exp(-(t - dur) * 6))
    ham = np.exp(-t * 60) * rng.normal(0, 0.03, L) * vel
    return (out * att * rel + ham) * 0.18
L = np.zeros(N + SR * 4); R = np.zeros(N + SR * 4)
def play(t0, notes, dur=1.5, vel=0.5):
    for nm in notes.split():
        s = piano(f(nm), dur, vel * rng.uniform(0.9, 1.05)); i = int((t0 + rng.uniform(0, 0.012)) * SR)
        pan = np.clip((np.log2(f(nm) / 261.6)) * 0.25, -0.6, 0.6)
        L[i:i + len(s)] += s * (1 - pan) ; R[i:i + len(s)] += s * (1 + pan)
def arp(t0, chord, beats, step=0.5, vel=0.4):
    ns = chord.split(); k = 0; t = t0
    while t < t0 + beats - 1e-6:
        play(t, ns[k % len(ns)], dur=1.2, vel=vel); k += 1; t += step
# --- score (seconds ~ shot timeline) ---
# present, rain (1.5-9.5): sparse A minor
play(1.6, "A2 E3", 3.5, 0.35); play(2.6, "C5", 1.5, 0.3); play(3.6, "B4", 1.2, 0.28); play(4.6, "E4", 2.5, 0.3)
play(5.6, "F2 C3", 3.5, 0.33); play(6.6, "A4", 1.5, 0.3); play(7.6, "G4", 1.2, 0.27); play(8.4, "E4", 1.5, 0.25)
# flashback warm (9.5-21.5): C G Am F arpeggios + melody
prog = [("C3 G3 C4 E4", "E5 D5 C5 G4"), ("G2 D3 G3 B3", "D5 B4 G4 B4"), ("A2 E3 A3 C4", "C5 E5 A4 C5"), ("F2 C3 F3 A3", "A4 C5 F5 E5")]
t = 9.5
for rep in range(3):
    for ch, mel in prog:
        if t >= 21.4: break
        arp(t, ch, 1.0 if False else 3.0, 0.5, 0.33)
        if rep > 0 or ch.startswith("G") or ch.startswith("A") or ch.startswith("F"):
            ms = mel.split(); play(t, ms[0], 1.4, 0.45); play(t + 1.0, ms[1], 0.9, 0.38); play(t + 1.5, ms[2], 1.3, 0.4)
        t += 3.0
    if t >= 21.4: break
# seasons montage (21.5-37.5): F C G Am, flowing 8ths, melody rising
prog2 = [("F2 C3 A3 C4", "A4 C5 F5"), ("C3 G3 E4 G4", "G4 C5 E5"), ("G2 D3 B3 D4", "B4 D5 G5"), ("A2 E3 C4 E4", "C5 E5 A5")]
t = 21.5
for rep in range(2):
    for ch, mel in prog2:
        arp(t, ch, 2.0, 0.25, 0.3)
        ms = mel.split(); play(t, ms[0], 0.9, 0.42); play(t + 0.75, ms[1], 0.7, 0.38); play(t + 1.25, ms[2], 0.9, 0.42)
        t += 2.0
# modern (37.5-41.5): Dm - Am, cooler, sparse
play(37.5, "D3 A3 F4", 2.0, 0.3); play(38.5, "D5", 1.0, 0.28); play(39.5, "A2 E3 C4", 2.0, 0.28); play(40.5, "C5", 1.0, 0.25)
# fading (41.5-49.5): almost silence, single fading notes
play(42.0, "E4", 2.5, 0.25); play(44.5, "D4", 2.5, 0.2); play(47.0, "A3 E4", 3.0, 0.16)
# reunion (49.5-65.5): F G Em Am F G C, melody swells
prog3 = [(49.5, "F2 C3 A3", "A4"), (51.5, "G2 D3 B3", "B4"), (53.5, "E2 B2 G3", "G4 B4"), (55.5, "A2 E3 C4", "C5"),
         (57.5, "F2 C3 A3 C4", "F5 E5"), (59.5, "G2 D3 B3 D4", "D5 G5"), (61.5, "C2 G2 E3 G3 C4", "E5 G5 C6")]
for t0, ch, mel in prog3:
    arp(t0, ch, 2.0, 0.5, 0.3 + 0.03 * (t0 - 49.5) / 2)
    ms = mel.split(); [play(t0 + 0.6 * i, m, 1.6, 0.45) for i, m in enumerate(ms)]
play(63.5, "C3 G3 E4 C5", 5.5, 0.32); play(66.0, "G5", 3.0, 0.22); play(67.5, "C6", 3.5, 0.18)
# --- reverb ---
ir_t = np.arange(int(SR * 2.8)) / SR
ir = rng.normal(0, 1, (2, len(ir_t))) * np.exp(-ir_t * 2.4); ir[:, 0] = 6
sos = butter(2, 5000, "low", fs=SR, output="sos"); ir = sosfilt(sos, ir)
music = np.stack([L, R])[:, :N]
wet = np.stack([fftconvolve(music[c], ir[c])[:N] for c in range(2)])
music = music + 0.06 * wet / np.abs(ir).sum() * 40
music /= np.abs(music).max() + 1e-9; music *= 0.55
# --- rain ---
def band(x, lo, hi): return sosfilt(butter(2, [lo, hi], "band", fs=SR, output="sos"), x)
noise = rng.normal(0, 1, (2, N))
rain = 0.6 * band(noise, 400, 7000) + 0.5 * sosfilt(butter(2, 900, "low", fs=SR, output="sos"), noise)
drops = np.zeros((2, N))
for _ in range(int(DUR * 35)):
    i = rng.integers(0, N - 2000); c = rng.integers(0, 2); fr = rng.uniform(1500, 5000); tt = np.arange(1200) / SR
    drops[c, i:i + 1200] += np.sin(2 * np.pi * fr * tt * (1 - tt * 20)) * np.exp(-tt * 300) * rng.uniform(0.2, 1)
rain = rain / np.abs(rain).max() + 0.25 * drops
tt = np.arange(N) / SR
env = np.interp(tt, [0, 1.2, 9.0, 10.0, 33.5, 34.0, 37.0, 37.5, 41.0, 42.0, 64.0, 69.5, 71],
                     [0, 1.0, 1.0, 0.05, 0.05, 0.25, 0.25, 0.35, 0.35, 1.0, 0.9, 0.6, 0.0])
rain = rain * env * 0.28
mix = music + rain
fade = np.interp(tt, [0, 0.8, 69.0, 71], [0, 1, 1, 0]); mix *= fade
mix /= np.abs(mix).max() / 0.89
pcm = (mix.T * 32767).astype(np.int16)
with wave.open("/workspace/work/day3650/audio/score.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
print("ok", pcm.shape)
