"""ElevenLabs voice catalog and local preferences."""
import transport
import json
import re
from urllib.parse import urlencode

PRESETS = [
    ("EXAVITQu4vr4xnSDxMaL", "Sarah", "female"),
    ("nPczCjzI2devNBz1zQrb", "Brian", "male"),
    ("cgSgspJ2msm6clMCkdW9", "Jessica", "female"),
    ("FGY2WhTYpPnrIDTdsKH5", "Laura", "female"),
    ("Xb7hH8MSUJpSbSDYk0k2", "Alice", "female"),
    ("cjVigY5qzO86Huf0OWal", "Eric", "male"),
    ("iP95p4xoKVk53GoZ742B", "Chris", "male"),
    ("CwhRBWXzGAHq8TQ4Fs17", "Roger", "male"),
]


def valid(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value))


def catalog(folder):
    result = {key: dict(id=key, name=name, gender=gender,
                        accent="british" if name == "Alice" else "american")
              for key, name, gender in PRESETS}
    path = folder / "voices.json"
    if path.exists():
        result.update(json.loads(path.read_text(encoding="utf8")))
    return list(result.values())


def fetch(key):
    result = {}
    query = {"page_size": 100}
    while True:
        status, _, body = transport.request("/v2/voices?" + urlencode(query), key)
        if status != 200:
            return status, {}
        page = json.loads(body)
        for voice in page["voices"]:
            uid = voice["voice_id"]
            labels = voice.get("labels") or {}
            if valid(uid):
                result[uid] = dict(id=uid, name=voice.get("name") or uid,
                                   gender=(labels.get("gender") or "").lower(),
                                   accent=(labels.get("accent") or "").lower(), synced=True)
        if not page.get("has_more"):
            return 200, result
        cursor = page.get("next_page_token")
        if not cursor or cursor == query.get("next_page_token"):
            return 502, {}
        query["next_page_token"] = cursor
