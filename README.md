<p align="center"><img src="docs/img/hero.png" alt="Qi Balance (气平衡) - TCM-inspired wellness biofeedback on a PineaCam" width="100%"></p>

<p align="center">
  <img alt="Hackathon" src="https://img.shields.io/badge/OpenBMB%20%C3%97%20ModelBest-PineaCam%20Hackathon%202026-orange">
  <img alt="Hardware" src="https://img.shields.io/badge/hardware-Sipeed%20MaixCAM2%20(AX630C)-blue">
  <img alt="MaixPy" src="https://img.shields.io/badge/MaixPy-4.12.6-informational">
  <img alt="Models" src="https://img.shields.io/badge/MiniCPM--V%20%7C%20MiniCPM5%20%7C%20VoxCPM2-MAP%20cloud-purple">
  <img alt="Not medical" src="https://img.shields.io/badge/NOT-a%20medical%20device-red">
  <img alt="No keys" src="https://img.shields.io/badge/secrets-none%20in%20repo-brightgreen">
</p>

# 🧘 Qi Balance (气平衡) — TCM-inspired wellness biofeedback on PineaCam

> **Your pulse, breath and voice — read by a camera and a mic, told back to you in the language of Traditional Chinese Medicine.**
> A standalone touchscreen app: 20 s baseline → 40 s guided slow breathing → 5 s "ahhh" → a transparent **0–100 balance score**, a gentle complexion note and a spoken TCM-style summary.

> ⚠️ **Honest disclaimer — please read.** Qi Balance is **wellness biofeedback only**. It measures ordinary physiological signals
> (camera-based pulse, breathing motion, voice/breath sounds) and *describes* them using TCM language **as a metaphor**. It does **not**
> measure qi, is **not** a diagnosis, and is **not** a medical device. Do not use it to make health decisions.

Built at the **OpenBMB / ModelBest PineaCam (松果CAM) hackathon**, Shenzhen (muShenzhen), **13 Dec 2026**, by **Kent G Lau**.
Landing page: <https://pineacam-qibalance-kl.fly.dev> (Fly.io app `pineacam-qibalance-kl`, source in [`site/`](site/)) · Demo shot list: [DEMO_SCRIPT.md](DEMO_SCRIPT.md) · If the camera is unavailable: [VIDEO_FALLBACK.md](VIDEO_FALLBACK.md)

## 📑 Contents
[At a glance](#-at-a-glance) · [Screens](#-screens) · [Architecture](#-system-architecture) · [Session flow](#-session-state-machine) · [Signal processing](#-signal-processing-pipeline) · [Cloud fallbacks](#-cloud-calls-and-fallbacks) · [Deployment](#-deployment-topology) · [Models](#models-used) · [Scoring](#scoring-formula-transparent) · [Run](#how-to-run) · [Demo tips](#-demo-tips) · [Limitations](#limitations) · [Credits](#-credits) · [中文说明](#中文说明)

## ✨ At a glance

| | |
|---|---|
| 🎥 **Camera pulse (rPPG)** | POS remote photoplethysmography on forehead + cheek ROIs → heart rate (bpm), HRV *proxy* (RMSSD), signal-quality flag GOOD / FAIR / POOR with reasons |
| 🌬️ **Breathing** | Shoulder (pose keypoints) or face-box vertical motion → breaths/min; guided circle at **6 breaths/min** (4 s in, 6 s out) |
| 🎤 **Voice + breath sounds** | 5 s held "ahhh" → pitch steadiness (CV), breathiness; breath-sound rhythm during the session (`board/audio_qi.py`) |
| 🔢 **Transparent score** | 0–100 from four published components (relax, breath, voice, stillness); missing signals are dropped, not guessed |
| 👁️ **望诊-style note** | MiniCPM-V-4.7-1B looks at one face crop and writes a gentle, non-diagnostic complexion observation |
| 🗣️ **Spoken summary** | MiniCPM5 writes the TCM-language narration (EN or ZH) from the measured numbers; VoxCPM2 speaks it |
| 🔌 **Standalone** | Runs on the board without CPM Harness / MiniCPM-o 5 — it needs only a MAP key for the cloud parts, and degrades gracefully without one |

## 📱 Screens

Illustrative renders of the on-device UI, drawn from the real layout in `board/main.py` with **synthetic values and no real face or session data**
(`scripts/make_graphics.py` regenerates them).

<table>
<tr>
<td align="center" width="25%"><img src="docs/img/screen-start.png" alt="Start screen"><br><b>1 · Start</b><br>Tips + disclaimer</td>
<td align="center" width="25%"><img src="docs/img/screen-baseline.png" alt="Baseline phase"><br><b>2 · Baseline</b><br>20 s, live bpm + quality</td>
<td align="center" width="25%"><img src="docs/img/screen-breathing.png" alt="Guided breathing with the expanding circle"><br><b>3 · Guided breathing</b><br>40 s at 6 / min</td>
<td align="center" width="25%"><img src="docs/img/screen-voice.png" alt="Voice step"><br><b>4 · "ahhh"</b><br>5 s held note</td>
</tr>
</table>

<p align="center"><img src="docs/img/screen-results.png" alt="Results screen: score dial, components, complexion observation, narration" width="560"><br><i>5 · Results — score dial, components, MiniCPM-V observation, MiniCPM5 narration (spoken by VoxCPM2)</i></p>

## 🏗️ System architecture

Camera, mic and speaker are each exclusive to one process on the board, so the app runs the camera loop in the main process, audio capture in its own
process (`audio_proc.py`), and cloud calls on a worker thread so the UI never blocks.

```mermaid
flowchart LR
  subgraph Board["PineaCam · Sipeed MaixCAM2 (AX630C NPU, MaixPy 4.12.6)"]
    CAM[("Camera")]:::hw
    MIC[("Microphone")]:::hw
    SPK[("Speaker")]:::hw
    TS[("2.4 in touchscreen")]:::hw
    subgraph NPU["On-chip models (NPU)"]
      FACE["yolov8n_face"]
      POSE["yolo11n_pose"]
      MELO["MeloTTS (fallback)"]
    end
    subgraph P1["main.py process"]
      RPPG["rppg.py<br/>POS pulse + HRV proxy"]
      BREATH["breathing rate<br/>shoulder / face-box motion"]
      STILL["stillness<br/>face-centre MAD"]
      SCORE["qi_score()<br/>0-100"]
      UI["UI + session state machine"]
    end
    subgraph P2["audio process"]
      AUD["audio_proc.py -> audio_qi.py<br/>pitch CV, breathiness, breath rhythm"]
    end
    NAR["narrate.py<br/>narration + speech"]
  end
  subgraph MAP["MAP cloud · api.modelbest.cn"]
    V["MiniCPM-V-4.7-1B<br/>complexion note"]
    L["MiniCPM5-15B-A2.5B<br/>(fallback MiniCPM5-2B)"]
    T["VoxCPM2<br/>/v1/audio/speech"]
  end
  CAM --> FACE --> RPPG
  CAM --> POSE --> BREATH
  FACE --> STILL
  MIC --> AUD
  RPPG --> SCORE
  BREATH --> SCORE
  STILL --> SCORE
  AUD --> SCORE
  SCORE --> UI
  UI -- "face crop" --> V
  SCORE -- "metrics JSON" --> L
  V --> UI
  L --> NAR
  NAR -- "text" --> T -- "PCM audio" --> SPK
  NAR -. "offline fallback" .-> MELO -.-> SPK
  TS <--> UI
  classDef hw fill:#223,stroke:#88a,color:#fff
```

## 🔁 Session state machine

```mermaid
stateDiagram-v2
  [*] --> IDLE: app starts (menu or run.sh)
  IDLE --> BASELINE: tap START / --auto
  BASELINE: BASELINE (20 s)<br/>sit still, breathe normally
  BASELINE --> GUIDED: baseline window ends
  GUIDED: GUIDED (40 s)<br/>circle at 6 breaths/min
  GUIDED --> VOICE: guided window ends
  VOICE: VOICE (5 s)<br/>say a long "ahhh"
  VOICE --> ANALYZE: recording done
  ANALYZE: ANALYZE<br/>HR / BR / RMSSD / voice / stillness -> score
  ANALYZE --> RESULTS: score ready
  RESULTS: RESULTS<br/>score + components shown
  RESULTS --> NARRATION: cloud worker thread
  NARRATION: NARRATION<br/>MiniCPM-V note, MiniCPM5 text, VoxCPM2 speech
  NARRATION --> RESULTS: done / cached audio
  RESULTS --> IDLE: tap again
  RESULTS --> [*]: Exit (session JSON saved on board)
```

## 📈 Signal-processing pipeline

![Synthetic example of the three traces: raw channel, band-passed pulse, band-passed breathing](docs/img/signals.png)

```mermaid
flowchart TD
  subgraph PULSE["Pulse (rPPG)"]
    A1["Frame 30-40 fps"] --> A2["yolov8n_face box"]
    A2 --> A3["Forehead + cheek ROIs<br/>mean R,G,B per frame"]
    A3 --> A4["POS projection (Wang 2017)"]
    A4 --> A5["Detrend + Butterworth<br/>band-pass 0.7-3 Hz"]
    A5 --> A6["Zero-padded FFT peak -> bpm<br/>spectral SNR -> quality"]
    A5 --> A7["Peak intervals -> RMSSD (proxy)"]
  end
  subgraph BR["Breathing"]
    B1["yolo11n_pose shoulders<br/>(else face-box motion)"] --> B2["Vertical motion trace"]
    B2 --> B3["Band-pass 0.08-0.6 Hz"] --> B4["FFT peak -> breaths/min"]
  end
  subgraph VOICE["Voice + breath sounds"]
    C1["Mic PCM (separate process)"] --> C2["5 s 'ahhh': pitch mean / CV,<br/>HNR + spectral flatness"]
    C1 --> C3["Breath-sound envelope -> rhythm"]
  end
  subgraph MOVE["Stillness"]
    D1["Face-centre track"] --> D2["MAD spread in face-widths"]
  end
  A6 --> S["qi_score()<br/>weights 35 / 35 / 15 / 15"]
  B4 --> S
  C2 --> S
  D2 --> S
  S --> R["Qi Balance 0-100 + components"]
```

## ☁️ Cloud calls and fallbacks

Everything that needs the network is optional: the app still measures and scores without it (`--no-cloud`).

```mermaid
sequenceDiagram
  autonumber
  participant App as main.py (cloud worker thread)
  participant V as MiniCPM-V-4.7-1B
  participant L as MiniCPM5-15B-A2.5B
  participant L2 as MiniCPM5-2B
  participant T as VoxCPM2
  participant M as MeloTTS (on-chip)
  App->>V: face crop + "wellness only, no diagnosis" prompt
  V-->>App: complexion observation (or skipped)
  App->>L: measured numbers (10 s budget)
  alt answered
    L-->>App: TCM-language narration (EN / ZH)
  else timeout / error
    App->>L2: same prompt
    L2-->>App: narration
  else both fail
    App->>App: fixed template text
  end
  App->>T: text (disk cache checked first)
  alt cloud speech ok
    T-->>App: streamed PCM -> speaker (under audio lock)
  else error
    App->>M: synthesize locally
    M-->>App: PCM -> speaker (else a chime)
  end
```

## 🚀 Deployment topology

```mermaid
flowchart LR
  DEV["💻 Dev laptop (ThinkPad T14)<br/>scripts/deploy.sh"] -- "ssh + scp over hotspot Wi-Fi" --> BOARD
  subgraph BOARD["PineaCam board"]
    direction TB
    RUN["/root/qibalance/run.sh<br/>(flock camera lock, stops launcher)"]
    ENV[("/root/qibalance/qibalance.env<br/>MAP_API_KEY, mode 600<br/>board only, never in git")]
    SESS[("sessions/session-*.json<br/>board only, git-ignored")]
    MENU["/maixapp/apps/qibalance<br/>menu entry 'Qi Balance'"]
    MENU --> RUN
    ENV --> RUN
    RUN --> SESS
  end
  BOARD -- "HTTPS (key from env file)" --> MAP[("MAP API<br/>api.modelbest.cn")]
  GH[("GitHub repo<br/>code + docs, no keys")] -.-> DEV
  FLY["🌐 Fly.io static site<br/>pineacam-qibalance-kl<br/>(site/)"] -.-> GH
```

## 🧪 Demo tips
- **Light:** even, soft, from the front; no window behind you; no flickering lights. **Frame:** 50–80 cm away, face centred, shoulders in view.
- **Breathe audibly** during the guided phase and hold a steady "ahhh" close to the mic. The narration takes ~25 s to speak.
- The on-screen yellow **Tip** line tells you what to fix when signal quality is POOR (move closer, face the light, hold still).
- Full 60–90 s shot list: [DEMO_SCRIPT.md](DEMO_SCRIPT.md). No camera? See [VIDEO_FALLBACK.md](VIDEO_FALLBACK.md).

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

## Architecture (text version)

```text
 camera ─► yolov8n_face (NPU) ─► forehead + cheek ROIs ─► POS rPPG ─► heart rate, RMSSD proxy, signal quality
        └► yolo11n_pose (NPU) ─► shoulder motion ─► breathing rate      face-centre motion ─► stillness
 mic ─► audio_proc.py (separate process) ─► audio_qi.py ─► breath sounds (breathing rhythm) + 5 s "ahhh" (pitch CV → voice steadiness)
                                   │
                                   ▼
                    qi_score() ─► Qi Balance 0–100 + components ─► touchscreen results
                                   │
 face crop ─► MiniCPM-V-4.7-1B (MAP) ─► complexion observation (望诊-style, wellness only)
 metrics ───► MiniCPM5-15B-A2.5B (MAP; fallback MiniCPM5-2B, then a fixed template) ─► TCM-language narration
 narration ─► VoxCPM2 /v1/audio/speech (fallback on-chip MeloTTS, then a chime) ─► speaker
```

Qi Balance is a standalone MaixPy app: it does **not** use CPM Harness or MiniCPM-o, so it does not depend on
MiniCPM-o 5 access. The camera, microphone and speaker are each exclusive to one process; `run.sh` refuses to start
while Harness runs and holds `/tmp/pineacam-camera.lock`.

## MAP API key (env file on the board only)

The key is read from `$MAP_API_KEY` or `/root/qibalance/qibalance.env` (mode 600). Create it once, on the board:
```bash
ssh root@<board-ip> 'umask 077; printf "MAP_API_KEY=<YOUR_MAP_API_KEY>\n" > /root/qibalance/qibalance.env'
```
Replace `<YOUR_MAP_API_KEY>` with your own key. **Never commit the real env file or key**; `.gitignore` excludes `*.env`.
Without a key (or with `--no-cloud`) the app still measures and scores, and shows a template narration.

## 🌐 Landing page (Fly.io)

`site/` is a static one-page showcase (nginx, scale-to-zero). **Live:** <https://pineacam-qibalance-kl.fly.dev>

Deploy from this folder:
```bash
cd site && fly deploy        # app name and region live in site/fly.toml (shared-cpu-1x, 256 MB, auto-stop)
```

## 🙏 Credits
- **Kent G Lau** — idea, build and demo (solo), 13 Dec 2026.
- **OpenBMB / ModelBest** — MiniCPM-V, MiniCPM5, VoxCPM2 and the MAP API; hackathon organisers and the PineaCam (松果CAM) hardware.
- **Sipeed** — MaixCAM2 and MaixPy; **Axera** — AX630C NPU toolchain.
- **Ultralytics YOLO** family (yolov8n_face, yolo11n_pose model conversions run on the NPU; AGPL-3.0 upstream) and **MeloTTS** (offline fallback voice).
- **POS rPPG:** W. Wang, A. C. den Brinker, S. Stuijk, G. de Haan, *Algorithmic Principles of Remote PPG*, IEEE TBME 2017.
- numpy and scipy for the signal processing. TCM terms (望诊 etc.) are used only as a vocabulary, not as a clinical claim.

## 中文说明

**气平衡（Qi Balance）——松果CAM 上受中医启发的养生生物反馈。**

> **免责声明：** 气平衡仅用于养生生物反馈。它测量的是普通生理信号（摄像头脉搏、呼吸动作、声音/呼吸声），并用中医语言作为比喻来描述这些信号。它**不**测量“气”，**不是**诊断，**不是**医疗器械。请勿据此做出健康决定。

**功能：** 独立的 MaixPy 触摸屏应用（不依赖 Harness / MiniCPM-o）。点击开始后，先进行 20 秒基线测量（“坐稳，正常呼吸”），再跟随屏幕上的呼吸圆进行 40 秒引导式慢呼吸（每分钟 6 次：吸气 4 秒、呼气 6 秒），最后 5 秒发“啊——”的长音。屏幕实时显示人脸框、心率、呼吸频率和信号质量（GOOD / FAIR / POOR）。结果页显示基线与引导阶段的心率和呼吸频率、心率变异性参考值（RMSSD）、麦克风测得的声音指标、透明的 **气平衡分数（0–100）**、由 MiniCPM-V 对脸部截图做的温和望诊式观察，以及用中医语言写成并由扬声器朗读的总结。

**使用的模型：**
- 板上（AX630C NPU）：`yolov8n_face` 人脸检测（用于 rPPG 区域和头部动作）；`yolo11n_pose` 姿态（肩部动作 → 呼吸频率）；MeloTTS 作为离线备用语音合成。
- 云端（面壁 MAP API）：`MiniCPM-V-4.7-1B` 面色观察；`MiniCPM5-15B-A2.5B` 生成总结（备用 `MiniCPM5-2B`，再不行用固定模板）；`VoxCPM2` 朗读总结。
- 信号处理（numpy + scipy）：POS 远程光电容积脉搏波（rPPG）、带通滤波和 FFT 求心率；肩部或人脸框的纵向运动求呼吸频率；麦克风信号求音量、音高变化系数、气息声和呼吸节奏。

**硬件：** 松果CAM = 矽速科技 Sipeed MaixCAM2（AX630C NPU，Ubuntu 22.04，MaixPy 4.12.6），使用内置摄像头、麦克风、扬声器和 2.4 寸触摸屏，无需额外传感器。

**评分公式：** 各项取值 0..1，缺失项不计，其余权重重新归一化。
- 放松（35）：`clip((基线心率 − 引导后心率) / 8 bpm, 0, 1)`，脉搏信号质量为 POOR 时不计。
- 呼吸（35）：`clip(1 − |引导后呼吸频率 − 6| / 10, 0, 1)`。
- 声音（15）：“啊——”长音的音高稳定度 `clip(1 − pitch_CV / 0.25, 0, 1)`；5 秒采样中没有可用声音时不计。
- 稳定（15）：`clip(1 − motion / 1.0, 0, 1)`。
- `气平衡分数 = round(100 × Σ w·c / Σ w)`。

**如何运行：** 在电脑上执行 `scripts/deploy.sh`（复制到 `/root/qibalance`，并安装菜单入口）。按上文在板上创建 `/root/qibalance/qibalance.env`（只写占位说明，真实 Key 不入库）。然后在板子菜单点 **Qi Balance**，或通过 SSH 运行 `/root/qibalance/run.sh`（`--auto` 立即开始，`--selftest 20` 无界面自检，`--no-cloud`、`--no-audio` 关闭云端或麦克风）。结果保存在板上 `/root/qibalance/sessions/`。

**局限：** 摄像头测脉搏在良好条件下误差约 ±5–10 bpm，动作、光线暗或闪烁、逆光时更差；RMSSD 只是粗略参考；呼吸检测最好让肩膀入镜；养生用途，不作诊断。

## Submission

Submission = real-device demo video (see [DEMO_SCRIPT.md](DEMO_SCRIPT.md), fallback in [VIDEO_FALLBACK.md](VIDEO_FALLBACK.md)) +
this repository. The README states the models, hardware and how to run, and contains no keys.
