#!/usr/bin/env python3
"""Runs audio_qi in its own process so the mic capture never blocks the camera/UI loop (GIL).
Usage: audio_proc.py DURATION_S OUT_JSON"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio_qi
dur, out = float(sys.argv[1]), sys.argv[2]
try:
    ok = audio_qi.start(dur, mode="both")
    r = audio_qi.result(wait=True, timeout=dur + 20) if ok is not False else {"quality": "busy", "done": True}
except Exception as e:
    r = {"quality": "error", "quality_notes": [repr(e)[:200]], "done": True}
tmp = out + ".tmp"
json.dump(r, open(tmp, "w"))
os.replace(tmp, out)
