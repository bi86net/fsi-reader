"""Build a Mac ZIP from an explicit list of public files."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

base = Path(__file__).resolve().parent
version = (base / "VERSION").read_text().strip()
output = base.parent / f"FSI-Python-Mac-{version}.zip"
files = ("vendor/truststore-0.10.5-py3-none-any.whl", "vendor/certifi-2026.11.20-py3-none-any.whl", "test_accounts.py", "accounts.py", "accounts.html", "vendor/websocket_client-1.8.0-py3-none-any.whl", "app.py", "voices.py", "transport.py", "index.html", "VERSION",
         ".gitignore", "README.md", "启动.command", "更新.command", "package_mac.py")
import re
for name in files:
    path = base / name
    if path.resolve() != path or re.search(rb"(?:sk[-_]|AIza)[A-Za-z0-9_-]{20,}", path.read_bytes()):
        raise SystemExit(f"打包已停止，请检查链接或疑似密钥文件 {name}")
with ZipFile(output, "w", ZIP_DEFLATED) as archive:
    for name in files:
        archive.write(base / name, "fsi-reader/" + name)
with ZipFile(output) as archive:
    assert archive.testzip() is None
    assert all(entry.startswith("fsi-reader/") for entry in archive.namelist())
    assert archive.read("fsi-reader/VERSION").decode().strip() == version
print(output)
