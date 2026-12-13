"""audio_qi.py - microphone analysis for the Qi Balance demo (PineaCam / MaixCAM2).

Wellness biofeedback only: these are ordinary acoustic measurements (level, pitch
steadiness, breathiness, breathing rhythm). They are NOT a measurement of qi and NOT a
medical diagnosis.

Two phases:
  1. voice test    - user says "ahhh" for ~5 s      -> voice_test(5)
  2. breath sounds - user breathes near the mic     -> start(20, mode="breath") ... result(wait=True)

Only numpy is required (scipy is not used). The microphone is exclusive to one process, so the
recording thread holds flock /tmp/pineacam-audio.lock for the whole recording.

Public API
  start(duration_s=20, mode="breath", save_wav=None) -> bool   non-blocking, background thread
  result(wait=False, timeout=None) -> dict                      metrics (or {"running": True, ...})
  stop() -> None                                                end early; result() analyses what was captured
  level_db() -> float                                           live input level in dBFS (for UI meters)
  voice_test(seconds=5) -> dict                                 blocking helper, mode="voice"
  breath_test(seconds=20) -> dict                               blocking helper, mode="breath"
  analyze_pcm(samples_int16, sr=16000, mode="both") -> dict     pure analysis, no hardware
"""
import os
import subprocess
import threading
import time

import numpy as np

try:                      # import in the MAIN thread: maix registers signal handlers on import
    from maix import audio as _maix_audio
except Exception:         # not on the board (unit tests / laptop)
    _maix_audio = None

SR = 16000
LOCK_PATH = "/tmp/pineacam-audio.lock"
LOCK_WAIT_S = 20.0

# ---------------------------------------------------------------- analysis (pure numpy)

def _db(x, floor=-90.0):
    return float(max(floor, 20.0 * np.log10(max(float(x), 1e-9))))


def _frames(x, n, hop):
    if len(x) < n:
        return np.zeros((0, n), dtype=np.float32)
    k = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(k)[:, None]
    return x[idx]


def _pitch_frame(fr, sr, fmin=70.0, fmax=400.0):
    """Normalised autocorrelation pitch of one frame -> (f0_hz or None, r_peak)."""
    n = len(fr)
    x = fr - fr.mean()
    e = float(np.dot(x, x))
    if e < 1e-9:
        return None, 0.0
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    sp = np.fft.rfft(x, nfft)
    r = np.fft.irfft(sp * np.conj(sp))[:n]
    r = r / r[0]
    lags = np.arange(n)
    r = r * (n / np.maximum(n - lags, 1))          # unbiased correction
    lo, hi = int(sr / fmax), min(int(sr / fmin), n - 2)
    seg = r[lo:hi]
    if len(seg) < 3:
        return None, 0.0
    k = int(np.argmax(seg)) + lo
    rmax = float(r[k])
    # octave-error guard: prefer a half-lag peak when nearly as strong
    h = k // 2
    if h >= lo:
        w = r[max(lo, h - 2):h + 3]
        if len(w) and float(w.max()) > 0.88 * rmax:
            k = int(np.argmax(w)) + max(lo, h - 2)
            rmax = float(r[k])
    if 1 <= k < n - 1:                              # parabolic interpolation
        a, b, c = r[k - 1], r[k], r[k + 1]
        d = a - 2 * b + c
        off = 0.5 * (a - c) / d if abs(d) > 1e-12 else 0.0
        lag = k + float(np.clip(off, -1, 1))
    else:
        lag = float(k)
    return sr / lag, rmax


def analyze_voice(x, sr=SR):
    """x float32 in [-1,1]. Returns voice metrics (None where not measurable)."""
    out = dict(voice_rms_db=None, pitch_mean_hz=None, pitch_cv=None, breathiness=None,
               hnr_db=None, spectral_flatness=None, voiced_ratio=0.0, noise_floor_db=None, snr_db=None)
    n, hop = int(0.05 * sr), int(0.02 * sr)
    fr = _frames(x, n, hop)
    if len(fr) < 10:
        return out
    rms = np.sqrt(np.mean(fr ** 2, axis=1))
    rdb = 20 * np.log10(np.maximum(rms, 1e-9))
    floor = float(np.percentile(rdb, 10))
    out["noise_floor_db"] = round(floor, 1)
    cand = (rdb > floor + 8.0) & (rdb > -55.0)
    res = []
    for i in np.where(cand)[0]:
        f0, r = _pitch_frame(fr[i] * np.hanning(n), sr)
        res.append((i, f0, r))
    voiced = [(i, f0, r) for i, f0, r in res if f0 is not None and r > 0.45]
    out["voiced_ratio"] = round(len(voiced) / max(1, len(fr)), 3)
    if cand.any():
        top = rdb[cand]
        out["voice_rms_db"] = round(float(np.mean(top)), 1)
        out["snr_db"] = round(float(np.percentile(top, 75) - floor), 1)
    if len(voiced) < 8:
        return out
    idx = np.array([v[0] for v in voiced])
    f0 = np.array([v[1] for v in voiced])
    rr = np.array([v[2] for v in voiced])
    out["voice_rms_db"] = round(float(np.mean(rdb[idx])), 1)
    med = float(np.median(f0))
    keep = np.abs(f0 - med) < 0.25 * med             # drop octave jumps / outliers
    if keep.sum() >= 8:
        f = f0[keep]
        out["pitch_mean_hz"] = round(float(f.mean()), 1)
        out["pitch_cv"] = round(float(f.std() / f.mean()), 4)
    r = np.clip(rr, 0.01, 0.999)
    out["hnr_db"] = round(float(np.median(10 * np.log10(r / (1 - r)))), 1)
    # spectral flatness over voiced frames, 80 Hz - 5 kHz
    w = np.hanning(n)
    sp = np.abs(np.fft.rfft(fr[idx] * w, axis=1)) ** 2 + 1e-12
    fq = np.fft.rfftfreq(n, 1.0 / sr)
    band = (fq >= 80) & (fq <= 5000)
    s = sp[:, band]
    flat = np.exp(np.mean(np.log(s), axis=1)) / np.mean(s, axis=1)
    fl = float(np.median(flat))
    out["spectral_flatness"] = round(fl, 4)
    # breathiness proxy 0..1: low HNR + flat spectrum => breathy
    b = 0.6 * np.clip((12.0 - out["hnr_db"]) / 20.0, 0, 1) + 0.4 * np.clip((np.log10(max(fl, 1e-6)) + 3.0) / 2.0, 0, 1)
    out["breathiness"] = round(float(b), 2)
    return out


def analyze_breath(x, sr=SR, band=(0.1, 0.5)):
    """Breathing rate from the amplitude envelope of 300-3000 Hz breath noise."""
    out = dict(breath_rate_bpm=None, breath_confidence=0.0, envelope_depth_db=None)
    dur = len(x) / sr
    if dur < 8:
        return out
    X = np.fft.rfft(x)
    fq = np.fft.rfftfreq(len(x), 1.0 / sr)
    X[(fq < 300) | (fq > 3000)] = 0
    y = np.fft.irfft(X, len(x))
    n, hop = int(0.1 * sr), int(0.05 * sr)             # 20 Hz envelope
    fr = _frames(y.astype(np.float32), n, hop)
    if len(fr) < 100:
        return out
    env = 20 * np.log10(np.maximum(np.sqrt(np.mean(fr ** 2, axis=1)), 1e-7))
    k = 3
    env = np.convolve(env, np.ones(k) / k, mode="same")      # light smoothing
    fs = sr / hop
    t = np.arange(len(env))
    p = np.polyfit(t, env, 1)
    d = env - np.polyval(p, t)
    out["envelope_depth_db"] = round(float(np.std(d)), 2)
    d = d * np.hanning(len(d))
    nfft = 1 << 14
    ps = np.abs(np.fft.rfft(d, nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1.0 / fs)
    inb = (f >= band[0]) & (f <= band[1])
    ref = (f >= 0.05) & (f <= 1.5)
    if not inb.any() or float(np.median(ps[ref])) <= 0:
        return out
    j = int(np.argmax(np.where(inb, ps, 0)))
    conf_db = 10 * np.log10(ps[j] / max(float(np.median(ps[ref])), 1e-12))
    out["breath_rate_bpm"] = round(float(f[j] * 60.0), 1)
    out["breath_confidence"] = round(float(conf_db), 1)
    return out


def analyze_pcm(samples, sr=SR, mode="both"):
    """Pure analysis of int16/float samples -> metrics dict (see INTERFACE.md)."""
    a = np.asarray(samples)
    if a.dtype.kind in "iu":
        x = a.astype(np.float32) / 32768.0
    else:
        x = a.astype(np.float32)
    notes = []
    res = dict(mode=mode, duration_s=round(len(x) / sr, 2), n_samples=int(len(x)))
    if len(x) < sr:
        res.update(quality="no_signal", quality_notes=["less than 1 s of audio captured"], done=True)
        return res
    overall_db = _db(np.sqrt(np.mean(x ** 2)))
    clipped = float(np.mean(np.abs(x) > 0.98))
    res["overall_db"] = round(overall_db, 1)
    res["clipped_ratio"] = round(clipped, 4)
    v = analyze_voice(x, sr)
    b = analyze_breath(x, sr)
    res.update(v)
    res.update(b)
    quality = "ok"
    if overall_db < -75:
        quality = "no_signal"; notes.append("input is essentially silent (mic muted or held by another process?)")
    elif clipped > 0.01:
        quality = "clipped"; notes.append("input clipping: move back from the mic")
    elif mode in ("voice", "both"):
        if res["pitch_mean_hz"] is None:
            quality = "no_voice"; notes.append("no steady voiced sound found - say a long 'ahhh' closer to the mic")
        elif (res.get("snr_db") or 0) < 10:
            quality = "noisy"; notes.append("voice barely above room noise (SNR %.0f dB)" % (res.get("snr_db") or 0))
    if mode == "breath":
        if quality == "ok":
            if res["breath_rate_bpm"] is None or (res["envelope_depth_db"] or 0) < 1.5 or res["breath_confidence"] < 13.0:
                quality = "weak_breath"
                notes.append("no clear breathing rhythm (depth %s dB, confidence %s dB) - breathe audibly near the mic"
                             % (res["envelope_depth_db"], res["breath_confidence"]))
        if quality == "ok" and res["breath_rate_bpm"] is not None and (res["breath_rate_bpm"] < 6.6 or res["breath_rate_bpm"] > 29.4):
            quality = "weak_breath"
            notes.append("strongest rhythm sits at the edge of the 6-30 /min search band (%s /min) - likely drift, not breathing" % res["breath_rate_bpm"])
        if res.get("voiced_ratio", 0) > 0.3:
            notes.append("speech/humming during breath capture; breathing estimate less reliable")
    res["quality"] = quality
    res["quality_notes"] = notes
    res["done"] = True
    return res

# ---------------------------------------------------------------- capture thread

class _Capture:
    def __init__(self, duration_s, mode, save_wav):
        self.duration_s = float(duration_s)
        self.mode = mode
        self.save_wav = save_wav
        self.buf = bytearray()
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.done_ev = threading.Event()
        self.level = -90.0
        self.t0 = None
        self.error = None
        self.notes = []
        self.result = None
        self.thread = threading.Thread(target=self._run, name="qi-audio", daemon=True)

    def _run(self):
        lockf = None
        rec = None
        try:
            import fcntl
            lockf = open(LOCK_PATH, "a+")
            t_end = time.time() + LOCK_WAIT_S
            while True:
                try:
                    fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() > t_end:
                        self.error = "audio lock busy"
                        return
                    time.sleep(0.2)
            if _harness_running():
                self.notes.append("o5-harness-rs is running and may hold the microphone")
            if _maix_audio is None:
                raise RuntimeError("maix.audio not available")
            audio = _maix_audio
            rec = audio.Recorder(sample_rate=SR, format=audio.Format.FMT_S16_LE, channel=1, block=True)
            self.t0 = time.time()
            while not self.stop_ev.is_set() and time.time() - self.t0 < self.duration_s:
                d = rec.record(50)
                if d:
                    b = bytes(d)
                    with self.lock:
                        self.buf.extend(b)
                    a = np.frombuffer(b, dtype="<i2").astype(np.float32) / 32768.0
                    if len(a):
                        self.level = _db(np.sqrt(np.mean(a ** 2)))
                else:
                    time.sleep(0.01)
        except Exception as e:                                  # keep the UI alive
            self.error = "%s: %s" % (type(e).__name__, e)
        finally:
            try:
                del rec
            except Exception:
                pass
            if lockf is not None:
                try:
                    lockf.close()                               # releases flock
                except Exception:
                    pass
            self._finish()

    def _finish(self):
        try:
            with self.lock:
                pcm = bytes(self.buf)
            samples = np.frombuffer(pcm, dtype="<i2")
            if self.error and len(samples) < SR:
                q = "busy" if "lock" in self.error else "error"
                r = dict(mode=self.mode, duration_s=0.0, n_samples=int(len(samples)), quality=q,
                         quality_notes=[self.error] + self.notes, done=True)
            else:
                r = analyze_pcm(samples, SR, self.mode)
                r["quality_notes"] = list(r.get("quality_notes", [])) + self.notes
                if self.error:
                    r["quality_notes"].append(self.error)
            if self.save_wav and len(samples):
                _write_wav(self.save_wav, samples, SR)
            self.result = r
        except Exception as e:
            self.result = dict(mode=self.mode, quality="error", quality_notes=["%s: %s" % (type(e).__name__, e)], done=True)
        finally:
            self.done_ev.set()


def _write_wav(path, samples, sr):
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(np.asarray(samples, dtype="<i2").tobytes())


def _harness_running():
    try:
        return subprocess.run(["pgrep", "-x", "o5-harness-rs"], capture_output=True, timeout=2).returncode == 0
    except Exception:
        return False

_cap = None
_cap_lock = threading.Lock()


def start(duration_s=20, mode="breath", save_wav=None):
    """Start recording in a background thread. mode: "voice" | "breath" | "both". Returns False if already running."""
    global _cap
    with _cap_lock:
        if _cap is not None and not _cap.done_ev.is_set():
            return False
        _cap = _Capture(duration_s, mode, save_wav)
        _cap.thread.start()
        return True


def result(wait=False, timeout=None):
    """Metrics dict. While recording and wait=False: {"running": True, "elapsed_s", "level_db", "done": False}."""
    c = _cap
    if c is None:
        return dict(quality="error", quality_notes=["start() was not called"], done=True)
    if wait:
        c.done_ev.wait(timeout if timeout is not None else c.duration_s + LOCK_WAIT_S + 10)
    if not c.done_ev.is_set():
        return dict(running=True, done=False, mode=c.mode,
                    elapsed_s=round(time.time() - c.t0, 1) if c.t0 else 0.0, level_db=round(c.level, 1))
    return c.result


def stop():
    """End the recording early; result() then analyses what was captured."""
    if _cap is not None:
        _cap.stop_ev.set()


def level_db():
    """Live input level (dBFS) of the most recent 50 ms block; -90 when idle."""
    return _cap.level if _cap is not None and not _cap.done_ev.is_set() else -90.0


def is_running():
    return _cap is not None and not _cap.done_ev.is_set()


def voice_test(seconds=5, save_wav=None):
    """Blocking: record 'ahhh' for ~seconds and return the voice metrics."""
    if not start(seconds, "voice", save_wav):
        return dict(quality="busy", quality_notes=["a recording is already running"], done=True)
    return result(wait=True)


def breath_test(seconds=20, save_wav=None):
    """Blocking: record breathing sounds and return breath metrics."""
    if not start(seconds, "breath", save_wav):
        return dict(quality="busy", quality_notes=["a recording is already running"], done=True)
    return result(wait=True)


if __name__ == "__main__":
    import json, sys
    m = sys.argv[1] if len(sys.argv) > 1 else "voice"
    s = float(sys.argv[2]) if len(sys.argv) > 2 else 5
    print(json.dumps(voice_test(s) if m == "voice" else breath_test(s), ensure_ascii=False, indent=1))
