"""Signal processing for Qi Balance: remote PPG (POS method) heart rate, HRV proxy,
breathing rate from body/face motion. numpy + scipy only. Pure functions, testable offline."""
import numpy as np
from scipy import signal

HR_BAND = (0.7, 3.0)     # 42-180 bpm
STILL_LIMIT = 1.0      # score: motion at/above this (face-widths of robust spread) -> 0 points
MOVING_FLAG = 0.15    # on-screen 'moving' flag for the pulse quality
BR_BAND = (0.08, 0.6)    # 4.8-36 breaths/min


def resample(t, x, fs):
    """Resample irregular samples (t seconds, x [N] or [N,k]) onto a uniform grid at fs Hz."""
    t = np.asarray(t, dtype=np.float64)
    x = np.asarray(x, dtype=np.float64)
    if len(t) < 4:
        return None, None
    tu = np.arange(t[0], t[-1], 1.0 / fs)
    if x.ndim == 1:
        return tu, np.interp(tu, t, x)
    return tu, np.stack([np.interp(tu, t, x[:, k]) for k in range(x.shape[1])], axis=1)


def pos_pulse(rgb, fs):
    """Wang et al. 2017 'Plane-Orthogonal-to-Skin' rPPG. rgb: [N,3] mean skin colour per frame."""
    n = rgb.shape[0]
    l = max(int(1.6 * fs), 8)
    h = np.zeros(n)
    P = np.array([[0.0, 1.0, -1.0], [-2.0, 1.0, 1.0]])
    for start in range(0, n - l + 1):
        c = rgb[start:start + l].T
        m = c.mean(axis=1, keepdims=True)
        m[m == 0] = 1e-6
        cn = c / m
        s = P @ cn
        sd1 = s[1].std()
        hh = s[0] + (s[0].std() / sd1 if sd1 > 1e-9 else 0.0) * s[1]
        h[start:start + l] += hh - hh.mean()
    return h


def bandpass(x, fs, lo, hi, order=3):
    nyq = fs / 2.0
    hi = min(hi, nyq * 0.95)
    b, a = signal.butter(order, [lo / nyq, hi / nyq], btype="band")
    padlen = min(3 * max(len(a), len(b)), len(x) - 1)
    return signal.filtfilt(b, a, x, padlen=padlen)


def spectral_peak(x, fs, lo, hi):
    """Return (peak_hz, snr_db) of x inside [lo,hi] using a zero-padded Hann FFT."""
    n = len(x)
    nfft = max(8192, 1 << int(np.ceil(np.log2(n * 8))))
    spec = np.abs(np.fft.rfft(x * np.hanning(n), nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1.0 / fs)
    band = (f >= lo) & (f <= hi)
    if not band.any():
        return None, -99.0
    fb, sb = f[band], spec[band]
    i = int(np.argmax(sb))
    pk = fb[i]
    sig = (np.abs(fb - pk) <= 0.1 * max(pk, 0.3)) | (np.abs(fb - 2 * pk) <= 0.1 * max(pk, 0.3))
    noise = sb[~sig].sum()
    snr = 10 * np.log10(sb[sig].sum() / noise) if noise > 0 else 30.0
    return float(pk), float(snr)


def heart_rate(t, rgb, fs=15.0):
    """t: seconds, rgb: [N,3] ROI means. Returns dict(bpm, snr_db, rmssd_ms, n, fs) or None."""
    if len(t) < 3 or (t[-1] - t[0]) < 5.0:
        return None
    tu, ru = resample(t, rgb, fs)
    if tu is None or len(tu) < int(5 * fs):
        return None
    h = pos_pulse(ru, fs)
    h = signal.detrend(h)
    h = bandpass(h, fs, *HR_BAND)
    pk, snr = spectral_peak(h, fs, *HR_BAND)
    if pk is None:
        return None
    bpm = pk * 60.0
    # HRV proxy: RMSSD of inter-beat intervals from systolic peaks of the filtered pulse
    rmssd = None
    try:
        peaks, _ = signal.find_peaks(h, distance=max(1, int(fs * 60.0 / (bpm * 1.4))))
        if len(peaks) >= 5:
            ibi = np.diff(tu[peaks])
            med = np.median(ibi)
            ibi = ibi[np.abs(ibi - med) < 0.3 * med]
            if len(ibi) >= 4:
                rmssd = float(np.sqrt(np.mean(np.diff(ibi) ** 2)) * 1000.0)
    except Exception:
        pass
    return {"bpm": round(bpm, 1), "snr_db": round(snr, 1), "rmssd_ms": None if rmssd is None else round(rmssd, 1),
            "n": int(len(t)), "fs": round(len(t) / (t[-1] - t[0]), 1)}


def breathing_rate(t, y, fs=10.0):
    """t: seconds, y: vertical position (pixels) of shoulders / face. Returns dict(brpm, snr_db) or None."""
    if len(t) < 6 or (t[-1] - t[0]) < 8.0:
        return None
    tu, yu = resample(t, y, fs)
    if tu is None:
        return None
    yu = signal.detrend(yu)
    yu = bandpass(yu, fs, *BR_BAND, order=2)
    pk, snr = spectral_peak(yu, fs, *BR_BAND)
    if pk is None:
        return None
    return {"brpm": round(pk * 60.0, 1), "snr_db": round(snr, 1), "n": int(len(t))}


def motion_index(t, cx, cy, fw):
    """Std of face-centre position normalised by face width (0 = perfectly still)."""
    if len(cx) < 5:
        return None
    fw = float(np.median(fw)) or 1.0
    cx = signal.detrend(np.asarray(cx, dtype=np.float64))   # ignore slow drift / posture change
    cy = signal.detrend(np.asarray(cy, dtype=np.float64))
    # robust spread (MAD*1.4826) so a few detector glitches don't dominate
    rx = 1.4826 * np.median(np.abs(cx - np.median(cx)))
    ry = 1.4826 * np.median(np.abs(cy - np.median(cy)))
    return float(np.hypot(rx, ry) / fw)


def quality(hr, motion, light):
    """GOOD / FAIR / POOR flag from spectral SNR, motion and lighting."""
    issues = []
    if light is not None:
        if light < 20:
            issues.append("dim light")
        elif light > 225:
            issues.append("glare")
    if motion is not None and motion > MOVING_FLAG:
        issues.append("moving")
    snr = hr["snr_db"] if hr else -99
    if hr is None:
        issues.append("no pulse yet")
    if hr and snr >= 2 and not issues:
        return "GOOD", issues
    if hr and snr >= -2 and len(issues) <= 1:
        return "FAIR", issues
    return "POOR", issues


def qi_score(m):
    """Transparent Qi Balance score 0-100. Each component 0..1; missing components are dropped and
    remaining weights renormalised.
      relax  (35): resting-heart-rate drop baseline->guided, 8 bpm drop = full marks
      breath (35): guided breathing closeness to 6 breaths/min, |br-6| >= 10 -> 0
      voice  (15): voice steadiness 0..1 from the audio module
      still  (15): 1 - motion/STILL_LIMIT, STILL_LIMIT = 1.0 (body stillness during the session)
    """
    comps = {}
    hb, hg = m.get("hr_baseline"), m.get("hr_guided")
    if hb and hg:
        comps["relax"] = (35, min(max((hb - hg) / 8.0, 0.0), 1.0))
    bg = m.get("br_guided")
    if bg:
        comps["breath"] = (35, min(max(1.0 - abs(bg - 6.0) / 10.0, 0.0), 1.0))
    v = m.get("voice_steadiness")
    if v is not None:
        comps["voice"] = (15, min(max(float(v), 0.0), 1.0))
    mo = m.get("motion")
    if mo is not None:
        comps["still"] = (15, min(max(1.0 - mo / STILL_LIMIT, 0.0), 1.0))
    if not comps:
        return None, {}
    wsum = sum(w for w, _ in comps.values())
    score = round(100.0 * sum(w * c for w, c in comps.values()) / wsum)
    return int(score), {k: round(c, 2) for k, (w, c) in comps.items()}
