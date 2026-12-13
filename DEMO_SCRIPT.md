# Qi Balance (气平衡) - demo video shot list (60-90 s, filmed on the real PineaCam)

The hackathon docs do not set a video length; aim for about 90 s. Qi Balance is a standalone touchscreen app and does not
need MiniCPM-o 5, so every shot can be filmed today.

**A full session is about 20 s baseline + 40 s guided breathing + 5 s "ahhh" + analysis + narration.** That is longer than
90 s, so either speed up / cut the middle of the baseline and guided phases in editing, or record a shorter session with
`/root/qibalance/run.sh --auto --baseline 10 --guided 20` (say so in a caption).

## Setup
- **Light:** even, soft light on the face from the front. No bright window or lamp behind the person (backlight makes the
  face dark), no flickering lights. Earlier venue sessions had the face partly out of frame and dim light, and the pulse
  quality stayed POOR/FAIR.
- **Framing:** sit 50-80 cm from the camera, face centred, shoulders in frame (breathing uses shoulder motion). Keep the head still.
- **Camera:** a phone on a tripod that sees both the person's face and the board's touchscreen.
- **Sound:** put the phone mic near the board. The guided phase should pick up **audible breathing**, and the "ahhh" must be
  clearly audible. Keep the room quiet.
- Close other apps on the board; make sure Harness is not running. If the camera says `vi init failed`, reboot the board.

| # | Time | Shot | Say / do | On screen |
|---|---|---|---|---|
| 1 | 0-6 s | Board on the desk, app menu | "Qi Balance: TCM-inspired wellness biofeedback on a PineaCam." | Tap **Qi Balance** |
| 2 | 6-12 s | Start screen | "It measures real signals - pulse, breathing, voice - and describes them in TCM language. It does not measure qi and is not a diagnosis." | Disclaimer line readable |
| 3 | 12-25 s | Tap START; baseline | "Twenty seconds of normal breathing for a baseline." (speed up in editing) | Face box, skin ROIs, live bpm, breathing rate, GOOD/FAIR/POOR flag |
| 4 | 25-50 s | Guided slow breathing | Breathe audibly with the circle: "Six breaths a minute." | Expanding/contracting circle, bpm settling |
| 5 | 50-58 s | Voice step | Hold one steady **"ahhh"** for 5 s, close to the mic | "say a long 'ahhh'" prompt |
| 6 | 58-68 s | Results | "A transparent score: heart-rate change, breathing close to six a minute, voice steadiness, stillness." | Baseline → guided HR and breathing, HRV proxy, voice metrics, **Qi Balance score** and its parts, MiniCPM-V complexion observation |
| 7 | 68-88 s | Narration | Let the board speak; don't talk over it | Narration text on screen, spoken by **VoxCPM2** (about 25 s; trim if needed) |
| 8 | 88-90 s | End card | "On-chip face detection + MiniCPM-V-4.7-1B + MiniCPM5-15B-A2.5B + VoxCPM2 on a MaixCAM2." | Repo URL; "Wellness biofeedback, not a medical diagnosis" |

Tips: if the flag shows POOR, fix the light and framing before recording. Keep the disclaimer visible at least once.
