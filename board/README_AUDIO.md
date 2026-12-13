# Audio and narration modules - models and sources (for the final README)

Qi Balance is wellness biofeedback. The modules measure ordinary acoustic signals and narrate them in TCM-inspired
language. They do not measure qi and do not diagnose.

| Step | Model / method | Where it runs |
|---|---|---|
| Microphone capture | maix.audio.Recorder, 16 kHz mono | on the PineaCam (MaixCAM2), numpy only |
| Voice strength, pitch steadiness | frame RMS + normalised autocorrelation F0 (50 ms frames, 20 ms hop) | on the board, numpy |
| Breathiness | harmonic-to-noise ratio proxy + spectral flatness | on the board, numpy |
| Breathing rate from breath sounds | 300-3000 Hz amplitude envelope, spectral peak at 0.1-0.5 Hz | on the board, numpy |
| TCM-style narration | MiniCPM5-15B-A2.5B via the ModelBest MAP API (fallback MiniCPM5-2B, then a fixed template) | cloud (api.modelbest.cn) |
| Speech output | VoxCPM2 via MAP /v1/audio/speech (fallback MeloTTS on-chip when the camera AI-ISP is off; last resort a chime) | cloud + speaker via aplay |

Run on the board (key comes from the env file, never from the repo):

    cd /root/qibalance/board
    python3 audio_qi.py voice 5        # voice test
    python3 audio_qi.py breath 20      # breathing capture
    python3 test_device_full.py        # full flow: prompts, 5 s voice, 20 s breath, narration, spoken
    python3 tests/test_audio_synth.py  # laptop/board-independent analysis check on synthetic signals
