# INTERFACE.md - audio + narration modules (board/audio_qi.py, board/narrate.py)

Wellness biofeedback only. Nothing here measures qi or diagnoses anything.
Import order tip: `import audio_qi` in the MAIN thread (it imports maix, which registers signal handlers).
Both files only need numpy (stdlib otherwise). Board paths: /root/qibalance/board/ (and copies beside main.py).

## audio_qi.py

```python
import audio_qi

audio_qi.start(duration_s=20, mode="breath", save_wav=None) -> bool
    # non-blocking; background thread records 16 kHz mono and holds flock /tmp/pineacam-audio.lock while recording.
    # mode: "voice" | "breath" | "both".  Returns False if a recording is already running.
audio_qi.result(wait=False, timeout=None) -> dict
    # still recording: {"running": True, "done": False, "mode", "elapsed_s", "level_db"}
    # finished:        the metrics dict below (always has "done": True and "quality")
    # wait=True blocks until finished.
audio_qi.stop() -> None            # end early; result() analyses what was captured so far
audio_qi.level_db() -> float       # live dBFS of the last 50 ms (for a UI meter); -90.0 when idle
audio_qi.is_running() -> bool
audio_qi.voice_test(seconds=5, save_wav=None) -> dict    # blocking "say ahhh" test (mode="voice")
audio_qi.breath_test(seconds=20, save_wav=None) -> dict  # blocking breath capture (mode="breath")
audio_qi.analyze_pcm(int16_samples, sr=16000, mode="both") -> dict   # pure analysis, no hardware
```

Suggested flow: prompt "say ahhh" -> `voice_test(5)` -> then during the guided breathing
`start(20, 'breath')` ... `result(wait=True)`.
The camera loop must not call the blocking helpers (use start/result, or run audio_proc.py as a subprocess).

### Metrics dict (keys always present when done; value None = not measurable)

| key | meaning |
|---|---|
| mode, duration_s, n_samples, done | bookkeeping |
| quality | "ok" / "noisy" / "no_voice" / "weak_breath" / "no_signal" / "clipped" / "busy" / "error" |
| quality_notes | list[str], human-readable reasons (safe to show on screen) |
| overall_db, noise_floor_db, snr_db, clipped_ratio | levels (dBFS), SNR of voiced speech over the 10th-percentile floor |
| voice_rms_db | mean level of voiced frames, dBFS (about -30 quiet ... -10 loud) |
| pitch_mean_hz, pitch_cv | autocorrelation F0 over voiced frames; cv = std/mean (steadier voice -> lower; a held "ahhh" is typically 0.01-0.05) |
| voiced_ratio | fraction of 20 ms frames judged voiced |
| hnr_db, spectral_flatness, breathiness | breathiness proxy 0..1 (low HNR + flat spectrum = breathier) |
| breath_rate_bpm, breath_confidence, envelope_depth_db | breathing rate from the 300-3000 Hz amplitude envelope, 0.1-0.5 Hz (6-30 /min). **Trust it only when quality == "ok" in mode "breath"** (confidence >= 13 dB, rate 6.6-29.4 /min, depth >= 1.5 dB) |

Quality rules: voice mode needs >= 8 voiced frames, SNR >= 10 dB; breath mode needs a clear envelope peak.
Use `quality` as the gate: if it is not "ok", pass None for that metric into narrate.summarize.

### Example (real device, noisy venue, a person speaking near the mic)

```json
{"mode": "voice", "duration_s": 5.0, "n_samples": 80000, "overall_db": -16.2, "clipped_ratio": 0.0016,
 "voice_rms_db": -16.2, "pitch_mean_hz": 222.0, "pitch_cv": 0.0903, "breathiness": 0.44, "hnr_db": 6.5,
 "spectral_flatness": 0.0249, "voiced_ratio": 0.536, "noise_floor_db": -32.0, "snr_db": 18.2,
 "breath_rate_bpm": null, "breath_confidence": 0.0, "envelope_depth_db": null,
 "quality": "ok", "quality_notes": [], "done": true}
```

## narrate.py

```python
import narrate

narrate.summarize(metrics: dict, lang: str = "zh") -> str
    # "zh" or "en" (anything starting with "en" = English). Never raises, <= 10 s total
    # (MiniCPM5-15B-A2.5B, then MiniCPM5-2B; template fallback if the API fails, omits numbers or uses medical wording).
    # Returns 3-4 sentences + "\n" + one-line disclaimer, e.g. "仅为养生生物反馈，并非医疗诊断。" /
    # "Wellness biofeedback, not a medical diagnosis."  (the disclaimer is appended by code, not by the model)
narrate.last_meta() -> {"source": "llm:MiniCPM5-15B-A2.5B" | "template", "latency_s": float, "reason": str|None}
narrate.speak(text, lang=None, blocking=True) -> {"ok", "engine", "seconds", "synth_s", "error"}
    # VoxCPM2 (about 1.5-4 s to synthesize), disk-cached; fallback MeloTTS (fails while the camera AI-ISP is on),
    # last resort two short chimes (engine "chime", ok False). Plays with aplay under flock /tmp/pineacam-audio.lock.
    # blocking=False plays in a daemon thread and returns {"ok": None, "started": True}.
narrate.synthesize(text, lang=None, use_cache=True) -> (pcm_int16_bytes, rate, engine)
narrate.prewarm(list_of_fixed_prompts) -> int   # cache prompts while online so they still play if Wi-Fi drops
```

### Input metrics for summarize (flat dict; nested dicts are flattened; missing/None keys are simply left out)

| key (first alias wins) | unit | source |
|---|---|---|
| hr_baseline_bpm (hr_baseline) | bpm | camera rPPG, before guided breathing |
| hr_guided_bpm (hr_guided) | bpm | camera rPPG, after guided breathing |
| breath_rate_baseline_bpm (br_baseline_bpm) | /min | camera/pose |
| breath_rate_guided_bpm (br_guided_bpm, last resort breath_rate_bpm) | /min | camera/pose, or audio_qi when quality is "ok" |
| complexion_note (complexion) | str | camera colour note, mentioned briefly, never interpreted |
| score (qi_balance_score) | 0-100 | the app's composite "Qi Balance" score |
| voice_rms_db, pitch_cv, breathiness, pitch_mean_hz | | audio_qi voice_test result (only pass when its quality == "ok") |

The narration only states numbers it was given; hr_baseline, hr_guided and score are verified to appear verbatim in the
LLM text, otherwise the template text is used. Text containing treatment/diagnosis wording is rejected.

### Example

```python
m = {"hr_baseline_bpm": 78, "hr_guided_bpm": 71, "breath_rate_guided_bpm": 7.5, "complexion_note": "ruddy", "score": 72,
     "voice_rms_db": -16.2, "pitch_cv": 0.09, "breathiness": 0.44}
text = narrate.summarize(m, "zh")      # 3-4 sentences + disclaimer line
narrate.speak(text, "zh")              # blocks ~ length of speech (a 110-character text is ~25 s)
```

## Gotchas
- Mic and speaker are exclusive: everything takes flock /tmp/pineacam-audio.lock (recording waits up to 20 s, playback up to 45 s).
- After `import maix` Python's default SSL context cannot find the system CAs (CERTIFICATE_VERIFY_FAILED);
  narrate.py therefore passes an explicit CA bundle. Do the same if you add other HTTPS calls.
- The venue is noisy (noise floor about -30 dBFS): breathing-rate estimates need the user to breathe audibly right at the mic.
- Do not start o5-harness-rs while recording (it holds the mic; the result then has quality "no_signal" and a note).
