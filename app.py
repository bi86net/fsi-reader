"""Local FSI reader. Python 3.9+, bundled websocket-client."""
import voices
import accounts
import transport
import re
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text().strip()
DATA = Path.home() / "Library" / "Application Support" / "FSIReader"
CONFIG = DATA / "config.json"
LESSONS = DATA / "lessons.json"
TOKEN = secrets.token_hex(24)
LOCK = threading.Lock()


def save(path, data):
    tmp = path.with_suffix("." + secrets.token_hex(8))
    with tmp.open("xb") as f:
        f.write(data)
    tmp.replace(path)


def api_error(status, body, key):
    rid = ""
    """Return only safe diagnostic fields, never raw headers or HTML."""
    try:
        payload = json.loads(body[:32768])
        detail = payload.get("detail", payload.get("error", payload))
        if isinstance(detail, list):
            detail = detail[0] if detail else {}
        if isinstance(detail, str):
            detail = {"message": detail}
        rid = re.sub(r"[^a-zA-Z0-9_-]", "", str(detail.get("request_id") or ""))[:80]
        code = detail.get("status") or detail.get("code") or detail.get("type")
        message = detail.get("message") or detail.get("msg")
        fields = [v for v in (code, message) if isinstance(v, str)]
        info = " · ".join(fields).replace(key, "[已隐藏]")
        info = re.sub(r"sk_[a-zA-Z0-9_-]+", "[已隐藏]", info)[:420]
    except (ValueError, AttributeError, TypeError):
        info = ""
    lower = info.lower()
    if "detected_unusual_activity" in lower or "free tier access has been disabled" in lower:
        info = "detected_unusual_activity"
        hint = "ElevenLabs 检测到异常活动，已停用此账户的免费额度访问。请联系官方支持核查，或用系统语音继续。"
    elif "quota" in lower or "credit" in lower:
        hint = "请检查账户余额和密钥额度上限。"
    elif "permission" in lower or "api_key" in lower:
        hint = "请检查密钥和 Text to Speech 权限。"
    elif "voice" in lower:
        hint = "请在声音库同步账户声音，选择可用发音人。"
    elif "model" in lower:
        hint = "请核对当前套餐支持的模型，或手动切换模型。"
    elif status == 429:
        hint = "请求过于频繁，请稍后重试。"
    else:
        hint = "请核对账户限制和所选声音。"
    return ("ElevenLabs HTTP %s · %s %s%s" % (
        status, info or "服务未提供具体原因。", hint,
        "  请求编号 " + rid if rid else "")).encode()


def generate(voice, model, text, key):
    if model == "eleven_v4_turbo":
        status, mime, data = transport.turbo(voice, text, key)
    elif model == "eleven_v4":
        path = "/v1/text-to-dialogue?output_format=mp3_44100_128"
        payload = {"model_id": model, "inputs": [{"text": text, "voice_id": voice}]}
        status, mime, data = transport.request(path, key, payload)
    else:
        path = "/v1/text-to-speech/" + voice + "?output_format=mp3_44100_128"
        status, mime, data = transport.request(path, key, dict(text=text, model_id=model))
    if status != 200:
        return status, api_error(status, data, key)
    if not mime.startswith(b"audio/") or not data:
        return 502, "接口没有返回有效音频，请检查网络。".encode()
    return 200, data


class Reader(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", mime="text/plain", cache=None):
        if status == 400 and not body:
            body = "本地 HTTP 400 · 无法解析请求或配置。请检查 config.json 格式并重启工具。".encode()
            mime = "text/plain; charset=utf-8"
        self.send_response(status)
        self.send_header("X-FSI-Version", VERSION)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src blob:; frame-ancestors 'none'; base-uri 'none'")
        if cache:
            self.send_header("X-FSI-Cache", cache)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path != "/":
            return self.reply(404)
        page = (ROOT / "index.html").read_text(encoding="utf8")
        lessons = json.loads(LESSONS.read_text(encoding="utf8")) if LESSONS.exists() else None
        page = page.replace("<!--ACCOUNTS-->", (ROOT / "accounts.html").read_text(encoding="utf8"))
        page = page.replace("APP_VERSION", VERSION).replace("SESSION_TOKEN", TOKEN)
        page = page.replace("SAVED_LIST", json.dumps(lessons).replace("<", r"\u003c"))
        self.reply(200, page.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        if (self.headers.get("Host") != self.server.host or
                self.headers.get("Origin") != "http://" + self.server.host or
                self.headers.get("X-FSI") != TOKEN):
            return self.reply(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2_000_000:
                return self.reply(413)
            obj = json.loads(self.rfile.read(length))
            if self.path == "/list":
                if not isinstance(obj, list) or not obj or not all(
                    isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)
                    for row in obj):
                    return self.reply(400)
                save(LESSONS, json.dumps(obj, ensure_ascii=False).encode())
                return self.reply(204)
            if self.path == "/accounts":
                if obj.get("action") == "balance":
                    key = self.server.accounts.resolve(obj.get("id"))
                    if not key:
                        return self.reply(428)
                    status, _, raw = transport.request("/v1/user/subscription", key)
                    if status != 200:
                        return self.reply(status, api_error(status, raw, key))
                    info = json.loads(raw)
                    return self.reply(200, json.dumps({k: info.get(k) for k in
                        ("character_count", "character_limit", "tier")}).encode(), "application/json")
                rows = self.server.accounts.manage(obj)
                return self.reply(200, json.dumps(rows).encode(), "application/json")
            session = DATA / "playback.json"
            if self.path == "/playback":
                if (obj.get("model") not in ("system", "eleven_v4", "eleven_v4_turbo",
                                            "eleven_flash_v2_5", "eleven_multilingual_v2")
                        or obj.get("rate") not in ("0.5×", "0.75×", "1.0×", "1.25×", "1.5×")
                        or any(type(obj[k]) is not bool for k in ("hidden", "loop"))
                        or any(type(obj[k]) is not int or obj[k] < 1 for k in ("position", "start"))
                        or obj["account"] not in [""] + [r["id"] for r in self.server.accounts.rows()
                                                        if r["provider"] == "ElevenLabs" and r["enabled"]]):
                    return self.reply(400)
                fields = ("model", "rate", "account", "hidden", "loop", "position", "start")
                save(session, json.dumps({k: obj[k] for k in fields}).encode())
                return self.reply(204)
            prefs = DATA / "preferences.json"
            if self.path == "/preferences":
                if not (voices.valid(obj["selected"]) and
                        (not obj["second"] or voices.valid(obj["second"])) and
                        isinstance(obj["stars"], list) and all(map(voices.valid, obj["stars"]))):
                    return self.reply(400)
                obj.setdefault("times", 1)
                obj.setdefault("chinese", False)
                if type(obj["chinese"]) is not bool:
                    return self.reply(400)
                if type(obj["times"]) is not int or obj["times"] not in (*range(1, 11), 15, 20, 30, 50):
                    return self.reply(400)
                if obj.setdefault("zhMode", "each") not in ("each", "once", "first"):
                    return self.reply(400)
                obj["sharedEngine"] = True
                save(prefs, json.dumps({k: obj[k] for k in ("selected", "second", "stars", "times", "chinese", "sharedEngine", "zhMode")}).encode())
                return self.reply(204)
            if self.path in ("/library", "/sync"):
                if self.path == "/sync":
                    key = self.server.accounts.resolve(obj.get("account"))
                    if not key:
                        return self.reply(428)
                    status, items = voices.fetch(key)
                    if status != 200:
                        return self.reply(status)
                    save(DATA / "voices.json", json.dumps(items).encode())
                info = dict(items=voices.catalog(DATA),
                            playback=json.loads(session.read_text()) if session.exists() else {},
                            prefs=json.loads(prefs.read_text()) if prefs.exists() else {})
                return self.reply(200, json.dumps(info).encode(), "application/json")
            if self.path != "/clip":
                return self.reply(404)
            voice, model, text = obj["voice"], obj["model_id"], obj["text"]
            if (not voices.valid(voice)
                    or model not in ("eleven_multilingual_v2", "eleven_flash_v2_5", "eleven_v4", "eleven_v4_turbo")
                    or not isinstance(text, str) or not 0 < len(text) <= 5000):
                return self.reply(400, "本地校验失败，请检查声音、模型和句子长度（1–5000 字符）。".encode())
            if model == "eleven_v4" and len(text) > 2000:
                return self.reply(400, "请把 v4 的单条文本拆到 2000 字符以内。".encode())
            digest = hashlib.sha256(json.dumps([voice, model, text]).encode()).hexdigest()
            path = DATA / "audio" / (digest + ".mp3")
            with LOCK:
                if path.exists():
                    return self.reply(200, path.read_bytes(), "audio/mpeg", "hit")
                key = self.server.accounts.resolve(obj.get("account"))
                if not key:
                    return self.reply(428)
                if not key.isascii() or not key.isprintable() or " " in key:
                    return self.reply(400, "密钥格式有误，请只粘贴密钥本身。".encode())
                try:
                    status, data = generate(voice, model, text, key)
                except (ValueError, TypeError) as exc:
                    return self.reply(502, f"本地解析语音响应失败（{type(exc).__name__}）。".encode())
                if status != 200 or not data:
                    return self.reply(status if status != 200 else 502, data, "text/plain; charset=utf-8")
                save(path, data)
            self.reply(200, data, "audio/mpeg", "new")
        except (ValueError, TypeError, KeyError, AttributeError):
            self.reply(400)
        except accounts.Problem as exc:
            self.reply(409, str(exc).encode())
        except transport.TransportError as exc:
            self.reply(502, str(exc).encode())
        except (OSError, http.client.HTTPException):
            self.reply(502)


def server():
    os.umask(0o077)
    (DATA / "audio").mkdir(parents=True, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Reader)
    httpd.accounts = accounts.Store(DATA, ROOT, save)
    httpd.host = "127.0.0.1:" + str(httpd.server_port)
    return httpd


if __name__ == "__main__":
    with server() as httpd:
        url = "http://" + httpd.host + "/"
        print("FSI 英语朗读", VERSION, url, "\n请保留此窗口，按 Control+C 退出。", flush=True)
        webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
