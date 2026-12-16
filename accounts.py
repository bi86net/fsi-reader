"""Provider-scoped credentials. Public metadata never includes secret values."""
import ctypes as c
import json
import secrets
import sys
import threading

PROVIDERS = ("ElevenLabs", "OpenAI", "Google Cloud", "Azure", "其他")
LOCK = threading.RLock()


class Problem(Exception):
    pass


def keychain(uid, action, value=None):
    """Use macOS Security.framework directly, keeping credentials out of argv."""
    if sys.platform != "darwin":
        raise Problem("此系统没有 Mac 钥匙串，可手动选择本机文件。")
    service, account = b"FSIReader", uid.encode()
    sec = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    args = (None, len(service), service, len(account), account)
    if action == "add":
        raw = value.encode()
        status = sec.SecKeychainAddGenericPassword(*args, len(raw), raw, None)
    else:
        size, data, item = c.c_uint32(), c.c_void_p(), c.c_void_p()
        status = sec.SecKeychainFindGenericPassword(
            *args, c.byref(size), c.byref(data), c.byref(item))
        if status == -25300 and action == "delete":
            return
        if not status:
            try:
                if action == "read":
                    return c.string_at(data, size.value).decode()
                status = sec.SecKeychainItemDelete(item)
            finally:
                sec.SecKeychainItemFreeContent(None, data)
                cf.CFRelease(item)
    if status:
        raise Problem(f"钥匙串操作未完成（{status}），请检查访问权限。")


class Store:
    def __init__(self, folder, root, save):
        self.folder = folder
        self.index = folder / "accounts.json"
        self.save = save
        self.paths = {"user": folder / "config.json"}
        with LOCK:
            if not self.index.exists():
                records = []
                for source, path in self.paths.items():
                    if path.exists() and self.legacy(source):
                        records.append(dict(id="legacy", name="旧版配置", provider="ElevenLabs",
                                            storage=source, enabled=True, default=True))
                        break
                self.write(records)

    def legacy(self, source):
        try:
            return json.loads(self.paths[source].read_text(encoding="utf-8-sig"))["api_key"].strip()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return ""

    def write(self, rows):
        self.save(self.index, json.dumps(rows, ensure_ascii=False).encode())

    def rows(self):
        rows = json.loads(self.index.read_text(encoding="utf8"))
        for row in rows:
            if row["storage"] == "project":
                row.update(enabled=False, default=False)
        return rows

    def value(self, row):
        mode, uid = row["storage"], row["id"]
        if mode == "project":
            raise Problem("已停用项目目录密钥，请在密钥管理中添加到 Mac 钥匙串。")
        if mode in self.paths:
            key = self.legacy(mode)
        elif mode == "keychain":
            key = keychain(uid, "read")
        else:
            key = (self.folder / (uid + ".secret")).read_text()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise Problem("密钥文件缺失或内容无效，请在密钥管理中重新添加。")
        return key

    def resolve(self, uid):
        with LOCK:
            if not uid:
                return ""
            for r in self.rows():
                if r["id"] == uid and r["enabled"] and r["provider"] == "ElevenLabs":
                    return self.value(r)
            raise Problem("所选 ElevenLabs 密钥已禁用或不存在，请刷新页面后重新选择。")

    def manage(self, obj):
        with LOCK:
            rows = self.rows()
            action = obj.get("action")
            if action == "list":
                return rows
            name = obj.get("name", "").strip()
            if action == "add":
                provider, mode = obj["provider"], obj["storage"]
                if provider not in PROVIDERS or mode not in ("file", "keychain"):
                    raise Problem("不支持的服务商或存储位置。")
                row = dict(id=secrets.token_hex(16), provider=provider, storage=mode,
                           enabled=True, default=not any(r["provider"] == provider and r["default"] for r in rows))
            else:
                row = next((r for r in rows if r["id"] == obj.get("id")), None)
                if not row:
                    raise Problem("密钥记录不存在，请刷新。")
                provider = row["provider"]
            if action in ("add", "rename"):
                if not 1 <= len(name) <= 40 or name.startswith("sk_") or not name.isprintable():
                    raise Problem("请填写 1–40 字的名称，勿把密钥用作名称。")
                if any(r is not row and r["provider"] == provider and r["name"] == name for r in rows):
                    raise Problem("该服务商已有同名密钥。")
                row["name"] = name
            if action == "add":
                value = obj["key"].strip()
                if not value or len(value) > 4096 or not value.isascii() or not value.isprintable() or " " in value or value == name:
                    raise Problem("请只填写密钥本身，不能包含空格。")
                if mode == "keychain":
                    keychain(row["id"], "add", value)
                else:
                    self.save(self.folder / (row["id"] + ".secret"), value.encode())
                rows.append(row)
            elif action == "default":
                if not row["enabled"]:
                    raise Problem("请先启用。")
                for r in rows:
                    if r["provider"] == provider:
                        r["default"] = r is row
            elif action == "toggle":
                row["enabled"] = not row["enabled"]
                row["default"] = False
            elif action == "delete":
                if row["storage"] == "keychain":
                    keychain(row["id"], "delete")
                elif row["storage"] == "file":
                    (self.folder / (row["id"] + ".secret")).unlink(missing_ok=True)
                rows.remove(row)
            elif action != "rename":
                raise Problem("未知操作。")
            self.write(rows)
            return rows
