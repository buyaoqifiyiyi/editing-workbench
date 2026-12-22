#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
SKILL_ARGS=()
if [ ! -d "${HOME}/.agents/skills/editing-workbench" ]; then
  SKILL_ARGS+=(--sync-skill)
fi
if [ "$#" -eq 0 ]; then
  bash "${SCRIPT_DIR}/scripts/setup.sh" --plugin-only --install-copy --install-plugin "${SKILL_ARGS[@]}"
else
  bash "${SCRIPT_DIR}/scripts/setup.sh" --install-copy --install-plugin "${SKILL_ARGS[@]}" "$@"
fi
echo ""
echo "OpenEdit 工作台插件本体安装完成！请打开 Antigravity -> 左侧边栏「视频工作台」一键检测配置并下载推荐组合。"
if [ "$#" -eq 0 ]; then
  read -r -p "按回车键关闭窗口..." _
fi
