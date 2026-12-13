"""narrate.py - TCM-flavoured narration + speech for the Qi Balance demo (PineaCam / MaixCAM2).

Wellness biofeedback only: the narration restates measured numbers in traditional-Chinese-medicine
language (qi, shen, breath, yin-yang). It never claims to measure qi and never diagnoses.

Public API
  summarize(metrics: dict, lang="zh"|"en") -> str        MiniCPM5 via MAP, 10 s budget, template fallback
  last_meta() -> dict                                    {"source": "llm:<model>"|"template", "latency_s", "reason"}
  speak(text, lang=None, blocking=True) -> dict          VoxCPM2 -> MeloTTS fallback, plays under audio lock
  synthesize(text, lang=None) -> (pcm_bytes, rate, engine)   no playback; disk-cached so fixed prompts survive Wi-Fi drops
  prewarm(texts) -> int                                  cache fixed prompts while online

The MAP key is read at runtime from $MAP_API_KEY or the env files below. It is never printed or logged.
"""
import base64
import json
import os
import re
import struct
import subprocess
import ssl
import threading
import time
import urllib.request

import numpy as np

BASE = "https://api.modelbest.cn"
LOCK_PATH = "/tmp/pineacam-audio.lock"
ENV_FILES = ("/root/qibalance/qibalance.env", "/root/medlabel/medlabel.env")
LLM_MODELS = ("MiniCPM5-15B-A2.5B", "MiniCPM5-2B")
LLM_TIMEOUT_S = 10.0
APLAY_DEVICE = "plughw:0,1"

DISCLAIMER = {"zh": "仅为养生生物反馈，并非医疗诊断。", "en": "Wellness biofeedback, not a medical diagnosis."}

_meta = {"source": None, "latency_s": None, "reason": None}


def last_meta():
    return dict(_meta)


_CA = "/etc/ssl/certs/ca-certificates.crt"


def _ctx():
    """Explicit CA bundle: after import maix the default SSL context cannot find the system CAs
    (CERTIFICATE_VERIFY_FAILED), so never rely on the default paths."""
    try:
        return ssl.create_default_context(cafile=_CA if os.path.exists(_CA) else None)
    except Exception:
        return ssl.create_default_context()


def _api_key():
    k = os.environ.get("MAP_API_KEY", "").strip()
    if k:
        return k
    for p in ENV_FILES:
        try:
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if line.startswith("MAP_API_KEY="):
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v:
                        return v
        except OSError:
            continue
    return ""

# ------------------------------------------------------------------ metrics

_ALIASES = {
    "hr_baseline": ("hr_baseline_bpm", "hr_baseline", "baseline_hr", "hr_base_bpm"),
    "hr_guided": ("hr_guided_bpm", "hr_guided", "guided_hr", "hr_after_bpm"),
    "br_baseline": ("breath_rate_baseline_bpm", "br_baseline_bpm", "breath_baseline_bpm"),
    "br_guided": ("breath_rate_guided_bpm", "br_guided_bpm", "breath_guided_bpm", "breath_rate_bpm"),
    "complexion": ("complexion_note", "complexion"),
    "score": ("score", "qi_balance_score", "balance_score"),
    "voice_db": ("voice_rms_db",),
    "pitch": ("pitch_mean_hz",),
    "pitch_cv": ("pitch_cv",),
    "breathiness": ("breathiness",),
}


def _flat(m):
    out = {}
    for k, v in (m or {}).items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                out.setdefault(k2, v2)
        else:
            out[k] = v
    return out


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def normalize(metrics):
    flat = _flat(metrics)
    n = {}
    for key, names in _ALIASES.items():
        for nm in names:
            if nm in flat and flat[nm] not in (None, ""):
                n[key] = flat[nm]
                break
    for k in list(n):
        if k != "complexion":
            f = _num(n[k])
            if f is None:
                del n[k]
            else:
                n[k] = f
    return n


def _fmt(f, d=0):
    return ("%." + str(d) + "f") % f


def facts(n, lang):
    """Human-readable measured facts, used both in the LLM prompt and the template."""
    z = lang == "zh"
    L = []
    if "hr_baseline" in n:
        L.append(("基线心率 %s 次/分" if z else "baseline heart rate %s bpm") % _fmt(n["hr_baseline"]))
    if "hr_guided" in n:
        L.append(("引导呼吸后心率 %s 次/分" if z else "heart rate after guided breathing %s bpm") % _fmt(n["hr_guided"]))
    if "br_baseline" in n:
        L.append(("基线呼吸 %s 次/分" if z else "baseline breathing %s breaths/min") % _fmt(n["br_baseline"], 1))
    if "br_guided" in n:
        L.append(("引导后呼吸 %s 次/分" if z else "guided breathing %s breaths/min") % _fmt(n["br_guided"], 1))
    if "voice_db" in n:
        L.append(("发声强度 %s dBFS" if z else "voice level %s dBFS") % _fmt(n["voice_db"], 0))
    if "pitch_cv" in n:
        L.append(("音高稳定度（变异 %s%%）" if z else "pitch variability %s%%") % _fmt(n["pitch_cv"] * 100, 1))
    if "breathiness" in n:
        L.append(("气息感指数 %s（0-1）" if z else "breathiness index %s (0-1)") % _fmt(n["breathiness"], 2))
    if n.get("complexion"):
        L.append(("面色观察：%s" if z else "complexion note: %s") % n["complexion"])
    if "score" in n:
        L.append(("气息平衡分 %s/100（由上述指标合成的参考分）" if z else
                  "Qi Balance score %s/100 (a composite of the measured signals)") % _fmt(n["score"]))
    return L


def _must_have(n):
    return [_fmt(n[k]) for k in ("hr_baseline", "hr_guided", "score") if k in n]


def template_summary(n, lang):
    z = lang == "zh"
    s = []
    hb, hg = n.get("hr_baseline"), n.get("hr_guided")
    if hb is not None and hg is not None:
        d = hg - hb
        if d <= -2:
            tone = "心神渐趋安定，心率下降，这是“静则生阴”的表现" if z else "the heart settled, a calm-leaning (yin) shift"
        elif d >= 2:
            tone = "心率略有上升，像是阳气稍动，可再放慢呼吸" if z else "the heart rate rose a little, a more active (yang) shift; try breathing slower"
        else:
            tone = "心率基本平稳，阴阳大致相安" if z else "the heart rate stayed steady, yin and yang roughly even"
        s.append(("本次测得心率由 %s 次/分变为 %s 次/分，%s。" if z else
                  "Your heart rate went from %s to %s bpm: %s.") % (_fmt(hb), _fmt(hg), tone))
    elif hb is not None or hg is not None:
        v = hb if hb is not None else hg
        s.append(("本次测得心率约 %s 次/分，心神状态可作参考。" if z else
                  "Your heart rate measured about %s bpm, a reference for your shen (calm spirit).") % _fmt(v))
    else:
        s.append("这次没能稳定测到心率，请保持面部在光线良好处。" if z else
                 "I could not get a steady heart-rate reading this time; keep your face in good light.")
    bg, bb = n.get("br_guided"), n.get("br_baseline")
    if bg is not None:
        s.append(("呼吸约 %s 次/分，呼吸是气的出入，慢而匀称有助于调和气机。" if z else
                  "Breathing was about %s breaths per minute; in TCM the breath is the movement of qi, and slow, even breaths help harmonise it.") % _fmt(bg, 1))
    elif bb is not None:
        s.append(("呼吸约 %s 次/分，呼吸是气的出入。" if z else "Breathing was about %s per minute, the in-and-out movement of qi.") % _fmt(bb, 1))
    if n.get("complexion") or "pitch_cv" in n or "breathiness" in n:
        parts = []
        if n.get("complexion"):
            parts.append(("面色：%s" if z else "complexion: %s") % n["complexion"])
        if "pitch_cv" in n:
            parts.append(("声音音高变异 %s%%" if z else "pitch variability %s%%") % _fmt(n["pitch_cv"] * 100, 1))
        if "breathiness" in n:
            parts.append(("气息感 %s" if z else "breathiness %s") % _fmt(n["breathiness"], 2))
        s.append(("望诊与闻诊参考：" if z else "Look-and-listen notes: ") + ("；" if z else "; ").join(parts) + ("。" if z else "."))
    if "score" in n:
        s.append(("综合起来，气息平衡分为 %s/100，这是由测得指标合成的参考分，不是对“气”的直接测量。" if z else
                  "Together this gives a Qi Balance score of %s/100, a composite of the measured signals rather than a direct measurement of qi.") % _fmt(n["score"]))
    return " ".join(s)


def _prompt(n, lang):
    z = lang == "zh"
    fl = "\n".join("- " + f for f in facts(n, lang))
    if z:
        sysm = "你是一位温和的中医养生教练，用生物反馈结果为用户做简短点评。"
        user = ("以下是刚刚测得的真实数据：\n" + fl + "\n\n"
                "请用中文写3到4句话的点评（总共不超过110个汉字），语气温暖，融入中医的“气、心神、呼吸、阴阳”等概念。\n"
                "要求：必须原样写出上面的心率和气息平衡分数字；不得编造任何未提供的数字；"
                "不要声称测量了“气”，不要诊断疾病，不要给药物建议；缺失的指标不要提；只有同时给出前后两个数字时才可说上升或下降，气息平衡分只是单次分数，不要说它上升或下降；面色若提供，只简短带过，不要解读为气血或疾病；不要提及这些写作要求；"
                "只输出点评正文，不要标题、列表、表情符号，也不要写免责声明。")
    else:
        sysm = "You are a gentle TCM-inspired wellness coach commenting on biofeedback results."
        user = ("Real measurements just taken:\n" + fl + "\n\n"
                "Write a warm 3-4 sentence commentary in English (under 75 words in total) using TCM ideas (qi, shen/calm spirit, breath, yin-yang balance).\n"
                "Rules: state the heart-rate and Qi Balance score numbers exactly as given; invent no numbers; "
                "do not claim to measure qi; do not diagnose or advise medication; skip metrics not listed; say a value rose or fell only when both before and after numbers are given (the Qi Balance score is a single score, never say it rose or fell); mention complexion only briefly if given, never interpreting it as blood, qi or health status; never mention these writing rules; "
                "output only the commentary - no headings, lists, emoji, and no disclaimer.")
    return sysm, user


_LEAK = re.compile(r"原样|转述|写作要求|按要求|如要求|as instructed|as requested|the rules|exactly as given", re.I)
_UNSAFE = re.compile(r"治疗|诊断为|疾病|服药|处方|\bcure[sd]?\b|\btreat(s|ed|ment)\b|diagnos(is|es|ed) (of|with|as)|prescri", re.I)


def _clean(t):
    t = re.sub(r"<think>.*?</think>", "", t or "", flags=re.S)
    t = re.sub(r"</?think>", "", t)
    t = re.sub(r"[*#]+", "", t)
    t = re.sub(r"\s*\n+\s*", " ", t).strip()
    for d in DISCLAIMER.values():                       # we append our own disclaimer
        t = t.replace(d, "")
    t = re.sub(r"[（(]?\s*(仅为养生|本内容仅|以上仅|wellness biofeedback|this is not a medical)[^。.]*[。.]?[）)]?\s*$", "", t, flags=re.I).strip()
    return t


def _chat(model, system, user, timeout):
    body = json.dumps({"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                       "temperature": 0.6, "max_tokens": 700, "stream": False,
                       "chat_template_kwargs": {"enable_thinking": False}}).encode()
    req = urllib.request.Request(BASE + "/v1/chat/completions", data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + _api_key()})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d["choices"][0]["message"]["content"]


def summarize(metrics, lang="en"):
    """3-4 sentence TCM-flavoured narration + one-line disclaimer. Never raises."""
    lang = "zh" if str(lang or "en").lower().startswith("zh") else "en"   # English-only by default; --lang zh opts in
    t0 = time.time()
    try:
        n = normalize(metrics)
    except Exception:
        n = {}
    text, why = None, None
    _meta.update(source=None)
    if not n:
        why = "no usable metrics"
    elif not _api_key():
        why = "no API key"
    else:
        sysm, user = _prompt(n, lang)
        must = _must_have(n)
        for model in LLM_MODELS:
            left = LLM_TIMEOUT_S - (time.time() - t0)
            if left < 1.5:
                why = why or "timeout budget used"
                break
            try:
                cand = _clean(_chat(model, sysm, user, left))
                if len(cand) < 20:
                    why = "empty answer from " + model
                    continue
                if _LEAK.search(cand):
                    why = "%s leaked the instructions" % model
                    continue
                if _UNSAFE.search(cand):
                    why = "%s used medical-claim wording" % model
                    continue
                miss = [m for m in must if m not in cand]
                if miss:
                    why = "%s omitted measured numbers" % model
                    continue
                text = cand
                _meta.update(source="llm:" + model)
                break
            except Exception as e:                       # network, HTTP error, timeout, bad JSON
                why = "%s: %s" % (model, type(e).__name__)
    if text is None:
        text = template_summary(n, lang)
        _meta.update(source="template")
    _meta.update(latency_s=round(time.time() - t0, 2), reason=why if _meta["source"] == "template" else None)
    return text.rstrip() + "\n" + DISCLAIMER[lang]

# ------------------------------------------------------------------ speech

def _parse_wav_stream(data):
    """Concatenated VoxCPM2 chunks: first has a (maybe streaming) WAV header, rest raw PCM -> (pcm16, rate)."""
    rate = 24000
    if data[:4] == b"RIFF":
        i = data.find(b"fmt ")
        if i > 0:
            rate = struct.unpack("<I", data[i + 12:i + 16])[0] or rate
        j = data.find(b"data")
        data = data[j + 8:] if j > 0 else data[44:]
    return data[: len(data) // 2 * 2], rate


def _voxcpm(text, timeout=45):
    key = _api_key()
    if not key:
        raise RuntimeError("no API key")
    body = json.dumps({"model": "VoxCPM2", "input": text, "response_format": "wav"}).encode()
    req = urllib.request.Request(BASE + "/v1/audio/speech", data=body, headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    chunks, done = [], False
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        ctype = r.headers.get("Content-Type", "")
        if "event-stream" in ctype:
            for raw in r:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data: "):
                    continue
                ev = json.loads(line[6:])
                t = ev.get("type")
                if t == "speech.audio.delta":
                    chunks.append(base64.b64decode(ev.get("audio") or ev.get("delta") or ""))
                elif t == "speech.audio.done":
                    done = True
                    break
                elif t == "error":
                    raise RuntimeError("VoxCPM2 error event")
        else:                                            # plain WAV body
            chunks.append(r.read())
            done = True
    data = b"".join(chunks)
    if not done or len(data) < 1000:
        raise RuntimeError("VoxCPM2 returned no audio")
    return _parse_wav_stream(data)


_melo = None


def _melotts(text):
    global _melo
    from maix import nn
    if _melo is None:
        _melo = nn.MeloTTS(model="/root/models/melotts/melotts-zh.mud", language="zh", speed=0.9)
    pcm = bytes(_melo.infer(text, "", True))
    if len(pcm) < 1000:
        raise RuntimeError("MeloTTS returned no audio")
    try:
        rate = int(_melo.samplerate())
    except Exception:
        rate = 44100
    return pcm, rate


CACHE_DIR = "/root/qibalance/cache"


def _cache_path(text):
    import hashlib
    return os.path.join(CACHE_DIR, "tts_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16] + ".bin")


def _cache_get(text):
    try:
        b = open(_cache_path(text), "rb").read()
        return b[4:], struct.unpack("<I", b[:4])[0]
    except Exception:
        return None


def _cache_put(text, pcm, rate):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        files = sorted((os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.startswith("tts_")), key=os.path.getmtime)
        for f in files[:-60]:                              # keep the newest 60 clips
            os.remove(f)
        with open(_cache_path(text), "wb") as fh:
            fh.write(struct.pack("<I", rate) + pcm)
    except Exception:
        pass


def synthesize(text, lang=None, use_cache=True):
    """-> (pcm_int16_bytes, sample_rate, engine). Order: disk cache, VoxCPM2 (one retry), MeloTTS (needs AI-ISP off)."""
    text = re.sub(r"\s+", " ", text).strip()
    if use_cache:
        hit = _cache_get(text)
        if hit:
            return hit[0], hit[1], "cache"
    errs = []
    for attempt in (1, 2):
        try:
            pcm, rate = _voxcpm(text)
            if use_cache:
                _cache_put(text, pcm, rate)
            return pcm, rate, "VoxCPM2"
        except Exception as e:
            errs.append("VoxCPM2: %s" % type(e).__name__)
            if attempt == 1:
                time.sleep(1.0)
    try:
        pcm, rate = _melotts(text)
        return pcm, rate, "MeloTTS(fallback)"
    except Exception as e:
        errs.append("MeloTTS: %s: %s" % (type(e).__name__, str(e).strip()[:60]))
    raise RuntimeError("; ".join(errs))


def prewarm(texts):
    """Synthesize fixed prompts now (needs network) so they play offline later. Returns number cached/ready."""
    ok = 0
    for t in texts:
        try:
            synthesize(t)
            ok += 1
        except Exception:
            pass
    return ok


def _play_pcm(pcm, rate, gain_peak=0.85):
    a = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    pk = float(np.abs(a).max()) if len(a) else 0.0
    if pk > 0:
        a = a * min(4.0, gain_peak * 32767.0 / pk)                       # normalise loudness, bounded boost
    pre = np.zeros(int(rate * 0.25), dtype=np.float32)                 # let the codec wake up
    out = np.concatenate([pre, a, np.zeros(int(rate * 0.2), dtype=np.float32)]).clip(-32768, 32767).astype("<i2").tobytes()
    import fcntl
    lf = open(LOCK_PATH, "a+")
    t_end = time.time() + 45
    while True:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.time() > t_end:
                lf.close()
                raise RuntimeError("audio lock busy")
            time.sleep(0.2)
    try:
        p = subprocess.Popen(["aplay", "-q", "-D", APLAY_DEVICE, "-t", "raw", "-r", str(rate), "-f", "S16_LE", "-c", "1"],
                             stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        _, err = p.communicate(out, timeout=len(out) / (2.0 * rate) + 20)
        if p.returncode != 0:
            raise RuntimeError("aplay failed: " + (err or b"").decode("utf-8", "ignore")[:120])
    finally:
        lf.close()
    return dict(seconds=round(len(a) / rate, 2), peak=round(pk / 32768.0, 3))


def speak(text, lang=None, blocking=True):
    """Synthesize (VoxCPM2, else MeloTTS) and play on the speaker under the audio lock.
    Returns {"ok", "engine", "seconds", "synth_s", "error"}; never raises.
    blocking=False plays in a daemon thread and returns {"ok": None, "started": True}."""
    if not blocking:
        threading.Thread(target=speak, args=(text, lang, True), daemon=True).start()
        return {"ok": None, "started": True}
    t0 = time.time()
    try:
        pcm, rate, eng = synthesize(text, lang)
        synth = round(time.time() - t0, 2)
        info = _play_pcm(pcm, rate)
        return dict(ok=True, engine=eng, rate=rate, synth_s=synth, error=None, **info)
    except Exception as e:
        try:                                             # no voice engine: at least make an audible cue
            tt = np.arange(int(16000 * 0.25)) / 16000.0
            tone = (np.sin(2 * np.pi * 660 * tt) * 12000 * np.hanning(len(tt))).astype("<i2").tobytes()
            _play_pcm(tone + tone, 16000)
        except Exception:
            pass
        return dict(ok=False, engine="chime", error="%s: %s" % (type(e).__name__, str(e)[:200]))
