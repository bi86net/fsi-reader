#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ -d .git ] && git pull --ff-only; then
 echo '更新成功，请重新双击启动。'
else
 echo '未更新。请检查是否通过 Git 克隆、已登录 GitHub 且本地修改无冲突。ZIP 用户请下载新版解压替换。'
fi
read -r -p '按回车关闭'
