"""Optional Gemini helper. Every function returns None if no key / any failure -> callers fall back to rules."""
import json
import os
import re

import requests


def llm_enabled():
    return bool(os.getenv("GEMINI_API_KEY"))


def _call(prompt, json_mode):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
    cfg = {"responseMimeType": "application/json"} if json_mode else {}
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": cfg},
            timeout=90,
        )
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print("Gemini call failed:", e)
        return None


def llm_json(prompt):
    t = _call(prompt, True)
    if t is None:
        return None
    try:
        return json.loads(re.sub(r"```json|```", "", t).strip())
    except Exception:
        return None


def llm_text(prompt):
    return _call(prompt, False)
