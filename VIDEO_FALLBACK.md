# Qi Balance - filming notes if something fails on the day

Qi Balance does not use CPM Harness or MiniCPM-o 5, so the MiniCPM-o 5 outage (`404 model_not_found`) does not block it.
The fallbacks below cover the other things that can go wrong. Always film the **real board**.

| Problem | What to do |
|---|---|
| Pulse quality POOR (dim light, backlight, face out of frame) | Move to even front light, face centred, 50-80 cm away. The score still works: the heart-rate term is dropped and the other weights are renormalised. Show this honestly on camera. |
| Venue noise spoils the mic metrics | Record in a quieter corner; hold the "ahhh" closer to the mic. If the voice sample is unusable, the voice term is dropped, not scored 0. |
| Wi-Fi / MAP cloud unavailable | Run `/root/qibalance/run.sh --no-cloud`: measuring, scoring and results still work on the device, with a template narration. Caption it "cloud narration unavailable". |
| VoxCPM2 speech fails | The app falls back to on-chip MeloTTS, then a chime. Read the narration text on screen as a voice-over if nothing is spoken. |
| Session too long for the video | `/root/qibalance/run.sh --auto --baseline 10 --guided 20`, or speed up the middle of the phases in editing. |
| Touchscreen not reachable | Start over SSH with `--auto`. |
| Camera stuck (`vi init failed`) | Reboot the board. |

Before filming, you can check the pipeline without a person in front of the camera:
`/root/qibalance/run.sh --selftest 20` (headless; prints metrics). Do not use self-test footage as the demo.
