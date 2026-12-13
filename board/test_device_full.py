"""On-device test: real 5 s voice + 20 s breath sample -> TCM narration -> spoken.
Run on the board:  python3 /root/qibalance/board/test_device_full.py [--no-prompt] [--lang zh|en]
Camera numbers below are SAMPLE values (the camera module supplies the real ones)."""
import sys, json, time
sys.path.insert(0, "/root/qibalance/board")
import audio_qi, narrate

lang = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else "en"
prompts = "--no-prompt" not in sys.argv
def say(t):
    if prompts:
        r = narrate.speak(t, lang); print("  [speak]", t, "->", r.get("engine"), r.get("seconds"), r.get("error") or "")
say("请对着麦克风，持续发出啊的声音，五秒钟。三，二，一，开始。" if lang == "zh" else "Please say ahhh toward the microphone for five seconds. Three, two, one, go.")
v = audio_qi.voice_test(5, save_wav="/tmp/qi_voice.wav")
print("VOICE", json.dumps(v, ensure_ascii=False))
say("很好。接下来二十秒，请靠近麦克风，缓慢地深呼吸，让呼吸声被听到。开始。" if lang == "zh" else "Good. For the next twenty seconds, breathe slowly and audibly near the microphone. Begin.")
audio_qi.start(20, "breath", save_wav="/tmp/qi_breath.wav")
t0 = time.time(); lv = []
while True:
    r = audio_qi.result()
    if r.get("done"): break
    lv.append(r.get("level_db")); time.sleep(2)
b = audio_qi.result()
print("live levels (dBFS, every 2 s):", lv)
print("BREATH", json.dumps(b, ensure_ascii=False))
metrics = {"hr_baseline_bpm": 78, "hr_guided_bpm": 71, "breath_rate_baseline_bpm": 16.0,
           "breath_rate_guided_bpm": b.get("breath_rate_bpm") if b.get("quality") == "ok" else None,
           "complexion_note": "sample: ruddy", "score": 72}
for k in ("voice_rms_db", "pitch_cv", "breathiness", "pitch_mean_hz"):
    if v.get(k) is not None and v.get("quality") == "ok":
        metrics[k] = v[k]
print("METRICS->NARRATE", json.dumps(metrics, ensure_ascii=False))
text = narrate.summarize(metrics, lang)
print(narrate.last_meta()); print(text)
print("SPEAK", narrate.speak(text, lang))
