#!/bin/bash
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys;assert sys.version_info >= (3,9)' 2>/dev/null; then
 echo "需要 Python 3.9 或更新版本。请安装后重新启动。"
 open https://www.python.org/downloads/macos/
 read -r
 exit 1
fi
exec python3 app.py
