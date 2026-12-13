"""Analysis check on synthetic signals (no hardware). Run from board/: python3 tests/test_audio_synth.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np, audio_qi as a
sr = 16000; rng = np.random.default_rng(1)
def vowel(f0, dur, jit=0.01, amp=0.2, noise=0.002, breathy=0.0):
    n = int(dur * sr); t = np.arange(n) / sr
    f = f0 * (1 + jit * np.sin(2 * np.pi * 0.5 * t) + 0.003 * rng.standard_normal(n).cumsum() / 50)
    ph = 2 * np.pi * np.cumsum(f) / sr
    x = sum(np.sin(k * ph) / k for k in range(1, 15))
    return x / np.abs(x).max() * amp + breathy * amp * rng.standard_normal(n) + noise * rng.standard_normal(n)
ok = True
for f0, j, br in [(120, 0.005, 0), (210, 0.01, 0), (120, 0.01, 0.5)]:
    x = np.concatenate([0.002 * rng.standard_normal(sr), vowel(f0, 4, j, breathy=br), 0.002 * rng.standard_normal(sr // 2)])
    r = a.analyze_pcm((x * 32767).astype(np.int16), sr, "voice")
    good = abs(r["pitch_mean_hz"] - f0) < 0.05 * f0
    ok &= good
    print("f0", f0, "->", r["pitch_mean_hz"], "cv", r["pitch_cv"], "breathiness", r["breathiness"], "PASS" if good else "FAIL")
for bpm in (8, 12, 18, 26):
    n = sr * 20; t = np.arange(n) / sr
    x = (0.01 + 0.05 * (0.5 + 0.5 * np.sin(2 * np.pi * bpm / 60 * t))) * rng.standard_normal(n)
    r = a.analyze_pcm((x * 32767).astype(np.int16), sr, "breath")
    good = abs(r["breath_rate_bpm"] - bpm) < 1.0 and r["quality"] == "ok"
    ok &= good
    print("breath", bpm, "->", r["breath_rate_bpm"], r["quality"], "PASS" if good else "FAIL")
r = a.analyze_pcm((0.003 * rng.standard_normal(sr * 20) * 32767).astype(np.int16), sr, "breath")
good = r["quality"] == "weak_breath"; ok &= good
print("noise only ->", r["quality"], "PASS" if good else "FAIL")
sys.exit(0 if ok else 1)
