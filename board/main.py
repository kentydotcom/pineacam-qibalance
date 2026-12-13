#!/usr/bin/env python3
"""Qi Balance - TCM-inspired wellness biofeedback on PineaCam (Sipeed MaixCAM2).

Measures REAL physiological signals (camera pulse = remote PPG, breathing motion, voice) and narrates
them in TCM language. It does NOT measure qi and is NOT a diagnosis or medical device.

Usage (on the board):  python3 main.py [--auto] [--baseline 20] [--guided 40] [--selftest SECONDS] [--no-cloud]
"""
import os, sys, json, time as _t, threading, argparse, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, "/root/qibalance"):
    if p not in sys.path:
        sys.path.insert(0, p)

import numpy as np
from maix import camera, display, image, nn, app, touchscreen
import rppg
import qi_map

qi_map.load_env()

DISCLAIMER = "Wellness biofeedback only - not a measurement of qi, not a diagnosis."
FACE_MODEL = "/root/models/yolov8n_face.mud"
POSE_MODEL = "/root/models/yolo11n_pose.mud"
SESS_DIR = "/root/qibalance/sessions"
CROP_PATH = SESS_DIR + "/face_crop.jpg"

ap = argparse.ArgumentParser()
ap.add_argument("--auto", action="store_true", help="start a session immediately (no touch needed)")
ap.add_argument("--baseline", type=float, default=20)
ap.add_argument("--guided", type=float, default=40)
ap.add_argument("--selftest", type=float, default=0, help="headless: sample N seconds, print metrics, exit")
ap.add_argument("--lang", default="en", choices=["en", "zh"], help="narration language (default: English only)")
ap.add_argument("--no-cloud", action="store_true")
ap.add_argument("--no-audio", action="store_true")
ap.add_argument("--pose-every", type=int, default=3)
ap.add_argument("--exit-after", action="store_true", help="exit after results (for scripted runs)")
args, _ = ap.parse_known_args()

# ---------- optional audio worker modules (mic metrics + narration) ----------
audio_qi = narrate = None
AUDIO_ERR = NARR_ERR = ""
if not args.no_audio:
    try:
        import audio_qi  # noqa
    except Exception as e:
        audio_qi, AUDIO_ERR = None, repr(e)[:80]
try:
    import narrate  # noqa
except Exception as e:
    narrate, NARR_ERR = None, repr(e)[:80]


def log(*a):
    print(_t.strftime("%H:%M:%S"), *a, flush=True)


C_WHITE = image.Color.from_rgb(255, 255, 255)
C_GREEN = image.Color.from_rgb(60, 220, 120)
C_YELLOW = image.Color.from_rgb(255, 210, 60)
C_RED = image.Color.from_rgb(255, 80, 80)
C_CYAN = image.Color.from_rgb(80, 200, 255)
C_GOLD = image.Color.from_rgb(240, 190, 90)
C_BG = image.Color.from_rgb(18, 22, 30)
QCOL = {"GOOD": C_GREEN, "FAIR": C_YELLOW, "POOR": C_RED}


class Sampler:
    """Collects per-frame ROI colour means, face position and shoulder position."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.t, self.rgb, self.light = [], [], []
        self.cx, self.cy, self.fw = [], [], []
        self.pt, self.py = [], []          # pose shoulders (t, y)

    def window(self, t0, t1):
        def sel(ts, *arrs):
            idx = [i for i, x in enumerate(ts) if t0 <= x <= t1]
            return [np.array([ts[i] for i in idx])] + [np.array([a[i] for i in idx]) for a in arrs]
        return sel(self.t, self.rgb, self.light, self.cx, self.cy, self.fw), sel(self.pt, self.py)

    def metrics(self, t0, t1):
        (t, rgb, light, cx, cy, fw), (pt, py) = self.window(t0, t1)
        hr = rppg.heart_rate(t, rgb) if len(t) > 10 else None
        br = rppg.breathing_rate(pt, py) if len(pt) > 10 else None
        br_src = "pose-shoulders"
        if br is None and len(t) > 10:
            br = rppg.breathing_rate(t, cy)
            br_src = "face-box"
        mo = rppg.motion_index(t, cx, cy, fw) if len(t) > 5 else None
        li = float(np.mean(light)) if len(light) else None
        q, issues = rppg.quality(hr, mo, li)
        return {"hr": hr, "br": br, "br_src": br_src if br else None, "motion": mo, "light": li,
                "quality": q, "issues": issues, "fps": round(len(t) / max(t1 - t0, 1e-3), 1) if len(t) else 0}


def roi_mean(arr, x, y, w, h):
    H, W = arr.shape[:2]
    rois = [(x + 0.30 * w, y + 0.08 * h, x + 0.70 * w, y + 0.24 * h),     # forehead
            (x + 0.15 * w, y + 0.52 * h, x + 0.38 * w, y + 0.72 * h),     # left cheek
            (x + 0.62 * w, y + 0.52 * h, x + 0.85 * w, y + 0.72 * h)]     # right cheek
    acc, n = np.zeros(3), 0
    boxes = []
    for (x0, y0, x1, y1) in rois:
        x0, y0, x1, y1 = int(max(0, x0)), int(max(0, y0)), int(min(W, x1)), int(min(H, y1))
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        patch = arr[y0:y1:2, x0:x1:2, :3].reshape(-1, 3)
        acc += patch.sum(axis=0)
        n += patch.shape[0]
        boxes.append((x0, y0, x1 - x0, y1 - y0))
    if n == 0:
        return None, boxes
    return acc / n, boxes


def wrap(text, max_chars):
    out = []
    for para in str(text).replace("\r", "").split("\n"):
        words, line = para.split(" "), ""
        for wd in words:
            while len(wd) > max_chars:      # long CJK runs without spaces
                if line:
                    out.append(line); line = ""
                out.append(wd[:max_chars]); wd = wd[max_chars:]
            if len(line) + len(wd) + 1 > max_chars:
                out.append(line); line = wd
            else:
                line = (line + " " + wd).strip()
        if line:
            out.append(line)
    return out


class Session:
    IDLE, BASE, GUIDED, VOICE, ANALYZE, RESULTS = range(6)

    def __init__(self):
        self.state = self.IDLE
        self.t_start = 0
        self.result = None
        self.narration = ""
        self.observation = ""
        self.status = ""
        self.audio_handle = None      # breath-sound capture (baseline + guided)
        self.voice_handle = None      # 5 s 'ahhh' capture
        self.voice_t0 = None
        self.rec_t0 = None
        self.snapshot = None
        self.spoke = False


AUDIO_OUT = "/tmp/qibalance_audio.json"
VOICE_OUT = "/tmp/qibalance_voice.json"
VOICE_SECONDS = 5


def audio_start(dur, mode="breath", out=AUDIO_OUT):
    """Mic capture runs in a separate process (audio_proc.py) so it can't stall the camera loop."""
    if audio_qi is None:
        return None
    import subprocess
    try:
        for f in (out, out + ".rec"):
            if os.path.exists(f):
                os.remove(f)
        return subprocess.Popen([sys.executable, os.path.join(HERE, "audio_proc.py"), str(dur), out, mode],
                                stdout=subprocess.DEVNULL, stderr=open("/tmp/qibalance_audio.log", "a"))
    except Exception as e:
        log("audio start failed:", repr(e)[:120])
        return None


def audio_result(h, out=AUDIO_OUT, wait=25):
    if h is None:
        return None
    try:
        h.wait(timeout=wait)
    except Exception:
        h.kill()
        return {"quality": "timeout", "done": True}
    try:
        return json.load(open(out))
    except Exception as e:
        log("audio result failed:", repr(e)[:120])
        return None


def voice_steadiness(a):
    """0..1 from pitch coefficient of variation of the held 'ahhh' (audio_qi): cv 0 -> 1.0, cv >= 0.25 -> 0.
    None if no usable voice (then the voice term is dropped from the score)."""
    if not a or a.get("quality") not in ("ok",):
        return None
    cv = a.get("pitch_cv")
    if not isinstance(cv, (int, float)):
        return None
    return round(min(1.0, max(0.0, 1.0 - float(cv) / 0.25)), 2)


def analyze(sess, sampler, t_base0, t_base1, t_g1):
    base = sampler.metrics(t_base0, t_base1)
    guided = sampler.metrics(t_base1, t_g1)
    whole = sampler.metrics(t_base0, t_g1)
    ab = audio_result(sess.audio_handle)                      # breath sounds
    a = audio_result(sess.voice_handle, VOICE_OUT, 12)         # 'ahhh'
    m = {
        "hr_baseline": base["hr"]["bpm"] if base["hr"] else None,
        "hr_guided": guided["hr"]["bpm"] if guided["hr"] else None,
        "hrv_rmssd_baseline_ms": base["hr"]["rmssd_ms"] if base["hr"] else None,
        "hrv_rmssd_guided_ms": guided["hr"]["rmssd_ms"] if guided["hr"] else None,
        "br_baseline": base["br"]["brpm"] if base["br"] else None,
        "br_guided": guided["br"]["brpm"] if guided["br"] else None,
        "br_source": guided["br_src"] or base["br_src"],
        "motion": whole["motion"],
        "signal_quality_baseline": base["quality"], "signal_quality_guided": guided["quality"],
        "quality_issues": sorted(set(base["issues"] + guided["issues"])),
        "pulse_snr_db": [base["hr"]["snr_db"] if base["hr"] else None, guided["hr"]["snr_db"] if guided["hr"] else None],
        "sample_fps": whole["fps"],
        "voice": a,
        "breath_audio": ab,
        "voice_steadiness": voice_steadiness(a),
    }
    # Low-confidence pulse: keep the numbers but don't let them drive the score
    if base["quality"] == "POOR" or guided["quality"] == "POOR":
        m["hr_used_in_score"] = False
        score, comps = rppg.qi_score({k: v for k, v in m.items() if k not in ("hr_baseline", "hr_guided")})
    else:
        m["hr_used_in_score"] = True
        score, comps = rppg.qi_score(m)
    m["qi_balance_score"], m["score_components"] = score, comps
    m["br_baseline_bpm"], m["br_guided_bpm"] = m["br_baseline"], m["br_guided"]   # aliases for narrate.py
    if a:
        pass
    if ab:
        m["mic_breath_rate_bpm"] = ab.get("breath_rate_bpm")
    return m


def cloud_worker(sess):
    m = sess.result
    if sess.snapshot is None:
        m["observation_note"] = "no face crop captured this session"
    if not args.no_cloud and sess.snapshot is not None:
        sess.status = "MiniCPM-V observing complexion..."
        try:
            sess.observation = qi_map.observe(sess.snapshot)
            m["observation_wangzhen"] = sess.observation
            m["complexion_note"] = sess.observation
        except Exception as e:
            sess.observation = "(observation unavailable)"
            m["observation_error"] = repr(e)[:200]
            log("observe failed:", repr(e)[:200])
    sess.status = "MiniCPM5 writing TCM-style narration..."
    txt = ""
    if not args.no_cloud:
        try:
            mn = dict(m)
            if not m.get("hr_used_in_score"):
                # low-confidence pulse: don't let the narration talk about heart-rate changes
                for k in ("hr_baseline", "hr_guided", "hrv_rmssd_baseline_ms", "hrv_rmssd_guided_ms"):
                    mn.pop(k, None)
                mn["note"] = "camera pulse signal was too noisy this session"
            if narrate is not None and hasattr(narrate, "summarize"):
                txt = narrate.summarize(mn, lang=args.lang)
        except Exception as e:
            log("narrate.summarize failed:", repr(e)[:120])
        if not txt:
            txt = qi_map.summarize_fallback(mn)
    if not txt:
        txt = ("Your breath slowed toward a calm rhythm" if m.get("br_guided") else "Session complete") + \
              ". (Cloud narration unavailable.)"
    sess.narration = txt
    m["narration"] = txt
    save(m)
    sess.status = ""
    if narrate is not None and hasattr(narrate, "speak") and not args.no_cloud:
        sess.status = "speaking..."
        try:
            narrate.speak(txt, args.lang)
        except Exception as e:
            log("narrate.speak failed:", repr(e)[:120])
        sess.status = ""


def save(m):
    try:
        os.makedirs(SESS_DIR, exist_ok=True)
        fn = os.path.join(SESS_DIR, _t.strftime("session-%Y%m%d-%H%M%S.json"))
        json.dump(m, open(fn, "w"), ensure_ascii=False, indent=1)
        log("saved", fn)
        log("RESULT", json.dumps({k: m.get(k) for k in ("hr_baseline", "hr_guided", "br_baseline", "br_guided",
            "hrv_rmssd_baseline_ms", "hrv_rmssd_guided_ms", "motion", "signal_quality_baseline", "signal_quality_guided",
            "pulse_snr_db", "sample_fps", "voice_steadiness", "qi_balance_score", "score_components")}))
    except Exception as e:
        log("save failed", e)


def fmt(v, unit="", nd=0):
    if v is None:
        return "--"
    return ("%." + str(nd) + "f%s") % (v, unit)


def main():
    face = nn.YOLOv8(model=FACE_MODEL, dual_buff=False)
    pose = None
    try:
        pose = nn.YOLO11(model=POSE_MODEL, dual_buff=False)
    except Exception as e:
        log("pose model unavailable, breathing falls back to face box:", e)
    W, H = face.input_width(), face.input_height()
    cam = camera.Camera(W, H, face.input_format())
    headless = args.selftest > 0
    disp = None if headless else display.Display()
    ts = None
    if not headless:
        try:
            ts = touchscreen.TouchScreen()
        except Exception:
            ts = None
    log("camera %dx%d, face=%s pose=%s audio=%s narrate=%s" % (W, H, FACE_MODEL, bool(pose), bool(audio_qi), bool(narrate)))

    sampler, sess = Sampler(), Session()
    btn = [W // 2 - 110, H - 90, 220, 64]      # start / again button
    back = [0, 0, 70, 50]
    pressed_prev = False
    box_s = None
    live = {"hr": None, "br": None, "q": "POOR", "issues": []}
    last_live = 0
    frame_i, t_fps, fps = 0, _t.time(), 0.0
    t_base0 = t_base1 = t_g1 = 0
    last_frame_t = 0
    last_crop_t = 0
    os.makedirs(SESS_DIR, exist_ok=True)
    if args.auto or headless:
        sess.state = Session.BASE
        sess.t_start = _t.time()
        sess.audio_handle = audio_start(args.baseline + args.guided) if not headless else None
    t_end_self = _t.time() + args.selftest

    while not app.need_exit():
        img = cam.read()
        now = _t.time()
        frame_i += 1
        if frame_i % 15 == 0:
            fps = 15.0 / max(now - t_fps, 1e-3); t_fps = now
        collecting = sess.state in (Session.BASE, Session.GUIDED)

        # ---- face + rPPG ROI ----
        objs = face.detect(img, conf_th=0.5, iou_th=0.45)
        rois = []
        if objs:
            if box_s is not None:   # stick to the tracked person (nearest to last box), not whoever is biggest
                bx, by = box_s[0] + box_s[2] / 2, box_s[1] + box_s[3] / 2
                o = min(objs, key=lambda b: (b.x + b.w / 2 - bx) ** 2 + (b.y + b.h / 2 - by) ** 2)
                if abs(o.x + o.w / 2 - bx) > box_s[2]:   # jumped to someone else: pick the largest instead
                    o = max(objs, key=lambda b: b.w * b.h)
            else:
                o = max(objs, key=lambda b: b.w * b.h)
            b = np.array([o.x, o.y, o.w, o.h], dtype=np.float64)
            box_s = b if box_s is None else 0.6 * box_s + 0.4 * b
            x, y, w, h = box_s
            if collecting:
                try:
                    arr = image.image2cv(img, ensure_bgr=False, copy=False)
                    mean, rois = roi_mean(arr, x, y, w, h)
                    if mean is not None:
                        sampler.t.append(now); sampler.rgb.append(mean); sampler.light.append(float(mean[1]))
                        sampler.cx.append(o.x + o.w / 2.0); sampler.cy.append(o.y + o.h / 2.0); sampler.fw.append(o.w)
                except Exception as e:
                    log("roi error", e)
            if (collecting or sess.state == Session.VOICE) and now - last_crop_t > 2.0 and w > 90:
                last_crop_t = now
                try:   # real session frame, face crop with a margin (keeps the most recent good one)
                    mx, my = 0.25 * w, 0.30 * h
                    cx0, cy0 = int(max(0, x - mx)), int(max(0, y - my))
                    cw, ch = int(min(W - cx0, w + 2 * mx)), int(min(H - cy0, h + 2 * my))
                    if cw > 40 and ch > 40:
                        img.crop(cx0, cy0, cw, ch).save(CROP_PATH)
                        sess.snapshot = open(CROP_PATH, "rb").read()
                except Exception as e:
                    log("snapshot failed", repr(e)[:100])
        else:
            box_s = None

        # ---- pose for breathing (every N frames) ----
        kp = None
        if pose is not None and collecting and frame_i % args.pose_every == 0:
            try:
                pobjs = pose.detect(img, conf_th=0.4, iou_th=0.45, keypoint_th=0.4)
                if pobjs:
                    po = max(pobjs, key=lambda b: b.w * b.h)
                    pts = po.points
                    ls, rs = (pts[10], pts[11]), (pts[12], pts[13])
                    if ls[1] > 0 and rs[1] > 0:
                        sampler.pt.append(now); sampler.py.append((ls[1] + rs[1]) / 2.0)
                        kp = (ls, rs)
            except Exception as e:
                log("pose error", e)

        # ---- state machine ----
        el = now - sess.t_start
        if sess.state == Session.BASE and el >= args.baseline:
            sess.state = Session.GUIDED
            t_base0, t_base1 = sess.t_start, now
        elif sess.state == Session.GUIDED and now - t_base1 >= args.guided:
            t_g1 = now
            if audio_qi is not None and not args.no_audio and not headless:
                sess.state, sess.voice_t0 = Session.VOICE, now
            else:
                sess.state = Session.ANALYZE
        elif sess.state == Session.VOICE:
            # start the 5 s 'ahhh' capture once the breath capture has released the mic
            if sess.voice_handle is None and (sess.audio_handle is None or sess.audio_handle.poll() is not None
                                              or now - sess.voice_t0 > 6):
                sess.voice_handle = audio_start(VOICE_SECONDS, "voice", VOICE_OUT)
                sess.voice_t0 = now
                if sess.voice_handle is None:
                    sess.state = Session.ANALYZE
            elif sess.voice_handle is not None and (sess.voice_handle.poll() is not None or now - sess.voice_t0 > VOICE_SECONDS + 14):
                sess.state = Session.ANALYZE
        if now - last_frame_t > 3.0 and box_s is not None:
            last_frame_t = now
            try:
                img.save(SESS_DIR + "/last_frame.jpg")
            except Exception as e:
                log("frame save failed", e)
        if headless and now >= t_end_self:
            try:
                img.save(SESS_DIR + "/last_frame.jpg")
            except Exception:
                pass
            m = sampler.metrics(sampler.t[0] if sampler.t else now - 1, now)
            log("SELFTEST frames=%d loop_fps=%.1f" % (len(sampler.t), fps), json.dumps(m, default=str))
            np.savez("/root/qibalance/sessions/selftest_raw.npz", t=np.array(sampler.t), rgb=np.array(sampler.rgb),
                     pt=np.array(sampler.pt), py=np.array(sampler.py), cy=np.array(sampler.cy))
            return
        if sess.state == Session.ANALYZE:
            sess.result = analyze(sess, sampler, t_base0, t_base1, t_g1)
            sess.state = Session.RESULTS
            threading.Thread(target=cloud_worker, args=(sess,), daemon=True).start()

        if collecting and now - last_live > 1.0:
            last_live = now
            mm = sampler.metrics(now - 12, now)
            live = {"hr": mm["hr"]["bpm"] if mm["hr"] else None, "br": mm["br"]["brpm"] if mm["br"] else None,
                    "q": mm["quality"], "issues": mm["issues"]}
            if frame_i % 2 == 0 or headless:
                log("live fps=%.1f hr=%s br=%s q=%s %s n=%d pose_n=%d" % (fps, live["hr"], live["br"], live["q"],
                    ",".join(live["issues"]), len(sampler.t), len(sampler.pt)))

        if headless:
            continue

        # ---- drawing ----
        if sess.state == Session.RESULTS:
            img = draw_results(sess, W, H, btn)
        else:
            if box_s is not None:
                x, y, w, h = [int(v) for v in box_s]
                img.draw_rect(x, y, w, h, C_GREEN, 2)
                for (rx, ry, rw, rh) in rois:
                    img.draw_rect(rx, ry, rw, rh, C_CYAN, 1)
            if kp:
                for (px, py_) in kp:
                    img.draw_circle(int(px), int(py_), 6, C_GOLD, -1)
            img.draw_rect(0, 0, W, 34, C_BG, -1)
            img.draw_string(78, 6, "Qi Balance  |  TCM-inspired biofeedback", C_GOLD, 1.4)
            img.draw_rect(back[0] + 6, 4, 58, 26, C_WHITE, 1)
            img.draw_string(back[0] + 12, 8, "Exit", C_WHITE, 1.2)
            if sess.state == Session.IDLE:
                img.draw_rect(0, H - 150, W, 150, C_BG, -1)
                img.draw_string(16, H - 142, "Sit 50-80 cm away, face the camera, even light.", C_WHITE, 1.3)
                img.draw_string(16, H - 118, "20 s baseline + 40 s guided slow breathing.", C_WHITE, 1.3)
                img.draw_rect(*btn, C_GREEN, -1)
                img.draw_string(btn[0] + 58, btn[1] + 18, "START", C_BG, 2.2)
            else:
                if sess.state == Session.BASE:
                    left = max(0, args.baseline - el)
                    title = "Baseline: sit still, breathe normally  %2ds" % int(left + 0.99)
                elif sess.state == Session.VOICE:
                    recording = sess.voice_handle is not None and os.path.exists(VOICE_OUT + ".rec")
                    if recording and sess.rec_t0 is None:
                        sess.rec_t0 = now
                    if recording:
                        left = max(0, VOICE_SECONDS - (now - sess.rec_t0))
                        title = "Voice step: say a long 'ahhh'  %ds" % int(left + 0.99)
                        img.draw_rect(0, 60, W, 120, C_BG, -1)
                        img.draw_string(W // 2 - 190, 78, "Say  'ahhhhh'  now", C_GREEN, 3.0)
                        img.draw_string(W // 2 - 190, 130, "hold one steady note", C_WHITE, 1.6)
                    else:
                        title = "Voice step: get ready..."
                        img.draw_rect(0, 60, W, 120, C_BG, -1)
                        img.draw_string(W // 2 - 190, 78, "Get ready to say 'ahhh'", C_YELLOW, 2.2)
                else:
                    ge = now - t_base1
                    left = max(0, args.guided - ge)
                    title = "Guided slow breathing (6/min)  %2ds" % int(left + 0.99)
                    import math
                    ph = (ge % 10.0) / 10.0           # 10 s cycle: 4 s in, 6 s out
                    r = 30 + 60 * (ph / 0.4 if ph < 0.4 else 1 - (ph - 0.4) / 0.6)
                    cx0, cy0 = W - 110, 150
                    img.draw_circle(cx0, cy0, int(r), C_CYAN, 3)
                    img.draw_circle(cx0, cy0, 92, C_WHITE, 1)
                    img.draw_string(cx0 - 52, cy0 + 100, "Breathe in" if ph < 0.4 else "Breathe out", C_CYAN, 1.5)
                img.draw_rect(0, H - 110, W, 110, C_BG, -1)
                img.draw_string(12, H - 104, title, C_WHITE, 1.4)
                img.draw_string(12, H - 72, "Heart %s bpm" % fmt(live["hr"]), C_RED, 2.2)
                img.draw_string(300, H - 72, "Breath %s /min" % fmt(live["br"], nd=1), C_CYAN, 2.2)
                qtxt = "signal: %s %s" % (live["q"], ("(" + ", ".join(live["issues"]) + ")") if live["issues"] else "")
                img.draw_string(12, H - 32, qtxt, QCOL.get(live["q"], C_WHITE), 1.2)
                if box_s is None:
                    img.draw_string(W // 2 - 150, H // 2, "No face - look at the camera", C_YELLOW, 1.6)
                hint = quality_hint(box_s, live, W)
                if hint:
                    img.draw_rect(0, H - 150, W, 38, C_BG, -1)
                    img.draw_string(12, H - 146, "Tip: " + hint, C_YELLOW, 1.7)
            img.draw_string(12, 40, DISCLAIMER, C_WHITE, 1.0)
        disp.show(img)

        # ---- touch ----
        if ts is not None:
            tx, ty, pressed = ts.read()
            if pressed:
                pressed_prev = True
            elif pressed_prev:
                pressed_prev = False
                cx_, cy_, _, _ = image.resize_map_pos_reverse(W, H, disp.width(), disp.height(), image.Fit.FIT_CONTAIN, tx, ty, 1, 1) \
                    if hasattr(image, "resize_map_pos_reverse") else (tx * W // disp.width(), ty * H // disp.height(), 1, 1)
                if cx_ < 80 and cy_ < 50:
                    app.set_exit_flag(True)
                elif btn[0] <= cx_ <= btn[0] + btn[2] and btn[1] <= cy_ <= btn[1] + btn[3] and \
                        sess.state in (Session.IDLE, Session.RESULTS):
                    sampler.reset(); sess = Session()
                    sess.state, sess.t_start = Session.BASE, _t.time()
                    sess.audio_handle = audio_start(args.baseline + args.guided)
        if args.exit_after and sess.state == Session.RESULTS and sess.narration and not sess.status:
            _t.sleep(8)
            return


def quality_hint(box, live, W):
    """Short on-screen advice when the pulse signal is poor."""
    if box is None:
        return "move closer, face the camera"
    tips = []
    if box[2] < 0.22 * W:
        tips.append("move closer")
    iss = live.get("issues") or []
    if "dim light" in iss:
        tips.append("face the light")
    if "glare" in iss:
        tips.append("turn away from glare")
    if "moving" in iss:
        tips.append("hold still")
    if not tips and live.get("q") == "POOR":
        tips = ["face the light", "hold still"]
    return " / ".join(tips) if live.get("q") == "POOR" or tips else ""


def draw_results(sess, W, H, btn):
    m = sess.result
    img = image.Image(W, H, image.Format.FMT_RGB888, bg=C_BG)
    img.draw_string(16, 10, "Qi Balance - results", C_GOLD, 1.7)
    sc = m.get("qi_balance_score")
    img.draw_string(W - 200, 6, "Score %s" % ("--" if sc is None else sc), C_GREEN, 2.2)
    y = 46
    lowc = "" if m.get("hr_used_in_score") else " (low confidence)"
    rows = [("Heart rate", "%s -> %s bpm%s" % (fmt(m["hr_baseline"]), fmt(m["hr_guided"]), lowc), C_RED),
            ("Breathing", "%s -> %s /min (%s)" % (fmt(m["br_baseline"], nd=1), fmt(m["br_guided"], nd=1), m.get("br_source") or "-"), C_CYAN),
            ("HRV proxy", "RMSSD %s -> %s ms" % (fmt(m["hrv_rmssd_baseline_ms"]), fmt(m["hrv_rmssd_guided_ms"])), C_WHITE),
            ("Signal", "%s / %s  %s" % (m["signal_quality_baseline"], m["signal_quality_guided"], ",".join(m["quality_issues"])[:40]),
             QCOL.get(m["signal_quality_guided"], C_WHITE))]
    a, ab = m.get("voice"), m.get("breath_audio")
    if a and a.get("quality") == "ok":
        vs = "ahhh pitch CV %.3f  breathy %s" % (a.get("pitch_cv") or 0, a.get("breathiness"))
    elif a:
        vs = "ahhh not usable: %s" % a.get("quality")
    else:
        vs = "not available" + (" (" + AUDIO_ERR[:30] + ")" if AUDIO_ERR else "")
    rows.append(("Voice", vs[:60], C_YELLOW))
    if ab and ab.get("breath_rate_bpm") is not None:
        rows.append(("Mic breath", "%s /min  (%s)" % (ab.get("breath_rate_bpm"), ab.get("quality")), C_CYAN))
    for k, v, c in rows:
        img.draw_string(16, y, k, c, 1.3)
        img.draw_string(150, y, v, C_WHITE, 1.3)
        y += 24
    comps = m.get("score_components") or {}
    img.draw_string(16, y, "score parts: " + "  ".join("%s %.2f" % kv for kv in comps.items()), C_GOLD, 1.1)
    y += 24
    body = sess.narration or sess.status or "..."
    if sess.observation:
        body = body + "\nObservation: " + sess.observation
    for line in wrap(body, 62)[:10]:
        img.draw_string(16, y, line, C_WHITE, 1.15)
        y += 19
    if sess.status:
        img.draw_string(16, H - 112, sess.status, C_YELLOW, 1.2)
    img.draw_rect(0, H - 92, W, 92, C_BG, -1)
    img.draw_string(16, H - 84, "Wellness biofeedback only.", C_YELLOW, 1.4)
    img.draw_string(16, H - 56, "Not a measurement of qi. Not a diagnosis.", C_WHITE, 1.3)
    btn[0], btn[1], btn[2], btn[3] = W - 122, H - 60, 114, 50
    img.draw_rect(btn[0], btn[1], btn[2], btn[3], C_GREEN, -1)
    img.draw_string(btn[0] + 10, btn[1] + 14, "AGAIN", C_BG, 1.8)
    return img


if __name__ == "__main__":
    try:
        main()
    except Exception:
        msg = traceback.format_exc()
        print(msg, flush=True)
        if args.selftest <= 0:
            try:
                d = display.Display()
                im = image.Image(d.width(), d.height(), bg=image.COLOR_BLACK)
                im.draw_string(0, 0, msg[-900:], image.COLOR_WHITE)
                d.show(im)
                _t.sleep(10)
            except Exception:
                pass
