# Qi Balance (气平衡) — TCM-inspired wellness biofeedback on PineaCam

> **Disclaimer:** Qi Balance is **wellness biofeedback only**. It measures ordinary physiological signals
> (camera-based pulse, breathing motion, voice/breath sounds) and *describes* them using Traditional Chinese
> Medicine language as a metaphor. It does **not** measure qi, is **not** a diagnosis, and is **not** a medical
> device. Do not use it to make health decisions.

Built at the OpenBMB / ModelBest PineaCam (松果CAM) hackathon, 13 Dec 2026.

## What it does
A standalone MaixPy touchscreen app (no Harness / MiniCPM-o needed):
1. **Start** → 20 s **baseline** ("sit still, breathe normally").
2. 40 s **guided slow breathing** with an expanding/contracting circle at 6 breaths/min (4 s in, 6 s out).
   Then a 5 s **voice step**: "say a long 'ahhh'" (its mic metrics feed the voice score).
3. Live camera preview with face box, rPPG skin ROIs, live **heart rate (bpm)**, **breathing rate (/min)** and a
   **signal-quality flag** (GOOD / FAIR / POOR with reasons: moving, dim light, glare) plus a yellow on-screen tip when POOR (move closer / face the light / hold still).
4. **Results**: baseline → guided heart rate, breathing rate, HRV proxy (RMSSD), mic voice/breath metrics,
   a transparent **Qi Balance score 0–100**, a gentle TCM-style complexion observation (望诊) of a face crop taken from the session video,
   and a TCM-language narration that is also spoken aloud.

## Models used
| Where | Model | Purpose |
|---|---|---|
| On-chip (AX630C NPU) | `yolov8n_face` (/root/models/yolov8n_face.mud) | face box for rPPG ROIs + head motion |
| On-chip | `yolo11n_pose` (17 keypoints) | shoulder motion → breathing rate (falls back to face-box motion) |
| On-chip (optional fallback TTS) | MeloTTS | speaks narration when cloud TTS is unavailable |
| Cloud (MAP API, api.modelbest.cn) | `MiniCPM-V-4.7-1B` | complexion / tongue-style observation of one snapshot, "wellness only, no diagnosis" |
| Cloud | `MiniCPM5-15B-A2.5B` (fallback `MiniCPM5-2B`) | TCM-language narration from the measured numbers |
| Cloud | `VoxCPM2` (/v1/audio/speech) | speaks the narration |

Signal processing (numpy + scipy on the board): POS remote-PPG (Wang et al. 2017) on forehead + cheek ROIs,
detrend, Butterworth band-pass 0.7–3 Hz, zero-padded FFT peak → bpm; spectral SNR; RMSSD from pulse peaks
(HRV *proxy*); breathing: shoulder (or face-box) vertical motion, band-pass 0.08–0.6 Hz, FFT peak → breaths/min.
Microphone metrics (board/audio_qi.py; breath sounds during the session, plus a 5 s 'ahhh' at the end): voice level, pitch mean/CV (steadiness), breathiness (HNR + spectral
flatness), breathing rhythm from breath sounds.

## Hardware
- PineaCam = Sipeed **MaixCAM2** (AX630C NPU, Ubuntu 22.04, MaixPy 4.12.6, Python 3.13), built-in camera,
  touchscreen, microphone and speaker. No extra sensors. (A thermal PMOD would add palm-warming, not used here.)

## Scoring formula (transparent)
Each component is 0..1; missing components are dropped and the remaining weights renormalised.
| Component | Weight | Formula |
|---|---|---|
| relax | 35 | `clip((HR_baseline − HR_guided) / 8 bpm, 0, 1)` — only used when pulse signal quality is not POOR |
| breath | 35 | `clip(1 − |BR_guided − 6| / 10, 0, 1)` |
| voice | 15 | held-"ahhh" pitch steadiness: `clip(1 - pitch_CV / 0.25, 0, 1)`; dropped if the 5 s sample has no usable voice |
| still | 15 | `clip(1 - motion / 1.0, 0, 1)`, motion = robust (MAD) spread of the face centre over the session, in face-widths. A normally seated person is well under 0.2 (at least 0.8 of the points). The on-screen 'moving' signal flag uses a stricter 0.15. |

`Qi Balance = round(100 × Σ w·c / Σ w)`. Code: `board/rppg.py: qi_score()`.

## How to run
On the T14 (or any machine with SSH to the board):
```bash
scripts/deploy.sh            # copies board/ to /root/qibalance and app/ to /maixapp/apps/qibalance
```
One-time: put your own MAP API key on the board (never in this repo):
```bash
ssh root@<board> 'umask 077; echo "MAP_API_KEY=<your key>" > /root/qibalance/qibalance.env'
```
Then either tap **Qi Balance** in the board's app menu (register with `python3 /maixapp/apps/gen_app_info.py`), or over SSH:
```bash
/root/qibalance/run.sh                 # touch START on screen
/root/qibalance/run.sh --auto          # start immediately; --baseline 20 --guided 40 to change phases
/root/qibalance/run.sh --selftest 20   # headless: sample 20 s, print metrics, save last_frame.jpg + raw npz
```
`run.sh` refuses to start while Harness (`o5-harness-rs`) is running, holds `/tmp/pineacam-camera.lock`, and
temporarily stops the launcher (which owns the display), restarting it on exit. Results are saved to
`/root/qibalance/sessions/session-*.json`. Flags: `--no-cloud`, `--no-audio`.

## Limitations
- Camera pulse (rPPG) is noisy: expect **±5–10 bpm** in good conditions and worse with movement, dim or flickering
  venue light, glare, makeup or darker exposure. The app shows a quality flag and ignores the heart-rate term in
  the score when quality is POOR.
- RMSSD from a 30 fps camera pulse is a rough HRV *proxy*, not clinical HRV.
- Breathing from shoulders needs shoulders in frame; otherwise it uses face-box motion, which is weaker.
- 20 s / 40 s windows give coarse frequency resolution (~±1–2 /min breathing).
- Camera, mic and speaker are each exclusive to one process on the board.
- TCM wording is metaphor for the measured numbers only; no diagnosis, no medical advice.

## Files
- `board/main.py` — app (UI, sampling, session flow); `board/rppg.py` — signal processing + score;
  `board/qi_map.py` — MAP client (vision observation, fallback narration); `board/audio_qi.py` — mic metrics;
  `board/narrate.py` — TCM narration + VoxCPM2/MeloTTS speech; `board/run.sh`; `app/` — launcher entry;
  `scripts/deploy.sh`. No keys are stored in this repository.

## Test log (13 Dec 2026, on the real board)
- Synthetic check on the board: 72 bpm pulse + noise -> 72.2 bpm; 6 /min breathing -> 5.9 /min; score maths verified.
- Live app: 35-40 fps camera loop with face detection + rPPG sampling (audio capture runs in its own process).
- 4 full sessions ran end to end on the device (display, guided circle, results, MiniCPM-V observation,
  MiniCPM5 narration, mic metrics, VoxCPM2 speech). The venue test frames had the face partly out of frame and
  dim light (ROI green ~24/255), so the pulse quality flag stayed POOR/FAIR and heart rate was correctly
  excluded from the score. Film with the face centred, 50-80 cm away and front-lit.
