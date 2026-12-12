#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
bash "${SCRIPT_DIR}/scripts/setup.sh" --tier core --install-copy --install-plugin "$@"
echo ""
echo "OpenEdit 视频工作台安装完成！请打开 Antigravity -> 左侧边栏「视频工作台」。"
if [ "$#" -eq 0 ]; then
  read -r -p "按回车键关闭窗口..." _
fi
