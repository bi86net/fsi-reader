"""macOS system curl. Credentials and text travel only via stdin."""
import json
import subprocess


def request(path, key, payload=None):
    config = 'header = ' + json.dumps("xi-api-key: " + key) + '\n'
    args = ["/usr/bin/curl", "-q", "--silent", "--connect-timeout", "12",
            "--max-time", "55", "--config", "-", "--write-out",
            "\n%{http_code}\n%{content_type}", "https://api.elevenlabs.io" + path]
    if payload is not None:
        args.extend(["-H", "Content-Type: application/json", "-H", "Accept: audio/mpeg"])
        config += "data-binary = " + json.dumps(json.dumps(payload)) + "\n"
    result = subprocess.run(args, input=config.encode(), capture_output=True)
    if result.returncode:
        tip = {5:"代理地址解析失败", 6:"无法解析 ElevenLabs 域名", 7:"无法连接服务器",
               28:"请求超时", 35:"TLS 连接失败", 60:"系统证书验证失败"}.get(
                   result.returncode, "网络请求失败")
        raise TransportError(f"{tip}（curl {result.returncode}），请检查本机网络和代理设置。")
    body, status, mime = result.stdout.rsplit(b"\n", 2)
    return int(status), mime.lower(), body


class TransportError(Exception):
    pass


def tls_context():
    """Prefer native macOS trust evaluation. Older Python uses bundled CA roots."""
    import ssl
    import sys
    from pathlib import Path
    from zipfile import ZipFile

    vendor = Path(__file__).resolve().parent / "vendor"
    if sys.platform == "darwin" and sys.version_info >= (3, 10):
        wheel = str(vendor / "truststore-0.10.5-py3-none-any.whl")
        if wheel not in sys.path:
            sys.path.insert(0, wheel)
        try:
            import truststore
            context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except (ImportError, OSError):
            context = None
        if context is not None:
            return context
    context = ssl.create_default_context()
    with ZipFile(vendor / "certifi-2026.11.20-py3-none-any.whl") as bundle:
        context.load_verify_locations(cadata=bundle.read("certifi/cacert.pem").decode("ascii"))
    return context


def turbo(voice, text, key):
    """One isolated session per uncached sentence. Never cache partial audio."""
    import base64
    import ssl
    import sys
    from pathlib import Path

    wheel = str(Path(__file__).parent / "vendor/websocket_client-1.8.0-py3-none-any.whl")
    if wheel not in sys.path:
        sys.path.insert(0, wheel)
    import websocket

    url = ("wss://api.elevenlabs.io/v1/text-to-dialogue/stream-input"
           "?model_id=eleven_v4_turbo&output_format=mp3_44100_128")
    ws = None
    try:
        ws = websocket.create_connection(url, timeout=45, redirect_limit=0,
                                         sslopt={"context": tls_context()})
        if ws.status != 101:
            raise TransportError("v4 Turbo 连接未升级为 WebSocket。")
        ws.send(json.dumps({"voices": [voice], "xi_api_key": key}))
        ws.send(json.dumps({"inputs": [{"text": text, "voice_id": voice, "new_turn": False}]}))
        ws.send(json.dumps({"close_socket": True}))
        audio = bytearray()
        while True:
            frame = ws.recv()
            if not frame:
                raise TransportError("v4 Turbo 连接提前结束，未缓存不完整音频。")
            msg = json.loads(frame)
            if msg.get("error") or msg.get("detail"):
                return 502, b"application/json", frame.encode() if isinstance(frame, str) else frame
            if msg.get("audio"):
                audio.extend(base64.b64decode(msg["audio"], validate=True))
            if msg.get("is_final"):
                return 200, b"audio/mpeg", bytes(audio)
    except websocket.WebSocketBadStatusException as exc:
        return exc.status_code or 502, b"application/json", exc.resp_body or b"{}"
    except ssl.SSLCertVerificationError as exc:
        code = getattr(exc, "verify_code", None)
        tip = {9: "证书尚未生效，请检查系统日期。", 10: "证书已过期，请检查系统日期。",
               62: "证书域名不匹配，请检查网络或代理。"}.get(
                   code, "请检查系统日期及网络代理的证书信任设置，可暂用 Flash v2.5。")
        raise TransportError(f"v4 Turbo 证书验证失败（{code or 'TLS'}）。{tip}") from None
    except (websocket.WebSocketException, OSError, ValueError):
        raise TransportError("v4 Turbo 连接或音频接收失败，请检查网络是否支持 WebSocket。") from None
    finally:
        if ws:
            ws.close(timeout=1)
