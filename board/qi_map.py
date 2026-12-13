"""Tiny MAP (ModelBest, OpenAI-compatible) client. Key comes from MAP_API_KEY env
(/root/qibalance/qibalance.env, mode 600). The key is never printed or logged."""
import base64, json, os, ssl, urllib.request, urllib.error

_CA = "/etc/ssl/certs/ca-certificates.crt"   # explicit CA bundle: default paths fail inside the maix runtime


def _ctx():
    try:
        return ssl.create_default_context(cafile=_CA if os.path.exists(_CA) else None)
    except Exception:
        return ssl.create_default_context()


API_BASE = os.environ.get("MAP_API_BASE", "https://api.modelbest.cn").rstrip("/")


def load_env(path="/root/qibalance/qibalance.env"):
    try:
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


def _key():
    return os.environ.get("MAP_API_KEY", "").strip()


def chat(messages, model, max_tokens=400, temperature=0.4, timeout=40):
    key = _key()
    if not key:
        raise RuntimeError("MAP_API_KEY not set")
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": False}
    req = urllib.request.Request(API_BASE + "/v1/chat/completions", data=json.dumps(payload).encode(),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError("MAP HTTP %s" % e.code)
    msg = data["choices"][0]["message"]
    return (msg.get("content") or "").strip()


def chat_image(jpeg, prompt, model="MiniCPM-V-4.7-1B", max_tokens=300):
    return chat([{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}]}],
        model, max_tokens=max_tokens, temperature=0.3)


OBSERVE_PROMPT = ("You are a gentle wellness coach inspired by Traditional Chinese Medicine observation (wang zhen). "
                  "Look at this face photo and describe, in at most 3 short sentences, only neutral visible cues: "
                  "complexion tone/brightness, apparent relaxation of the face, and (if the tongue is visible) its colour and coating. "
                  "Wellness only, NO diagnosis, no disease names, no medical advice. Plain English.")


def observe(jpeg):
    return chat_image(jpeg, OBSERVE_PROMPT)


def summarize_fallback(metrics):
    """Used only when the audio team's narrate.py is unavailable."""
    prompt = ("You are a calm wellness guide using Traditional Chinese Medicine language (qi, yin-yang, heart-shen, lung-breath) "
              "as metaphor. Using ONLY these measured biofeedback numbers, write 3-4 short encouraging sentences in English "
              "about how the person's breathing and heart rhythm settled. Mention that this is wellness biofeedback, not a "
              "measurement of qi and not a diagnosis. No medical advice.\nMetrics JSON: " + json.dumps(metrics, ensure_ascii=False))
    for model in ("MiniCPM5-15B-A2.5B", "MiniCPM5-2B"):
        try:
            txt = chat([{"role": "user", "content": prompt}], model, max_tokens=260)
            if "</think>" in txt:
                txt = txt.split("</think>")[-1].strip()
            if txt:
                return txt
        except Exception:
            continue
    return ""
