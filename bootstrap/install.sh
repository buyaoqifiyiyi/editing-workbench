#!/usr/bin/env bash
# One-line macOS/Linux installer for OpenEdit Video Workbench (plugin-only by default)
set -euo pipefail

REPO="${OPENEDIT_REPO:-buyaoqifiyiyi/editing-workbench}"
REF="${OPENEDIT_REF:-main}"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/openedit-bootstrap.XXXXXX")"
cleanup() {
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

REF_KIND=heads
if [[ "$REF" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  REF_KIND=tags
fi
TAR_URL="https://github.com/${REPO}/archive/refs/${REF_KIND}/${REF}.tar.gz"
echo "[OpenEdit] Downloading ${TAR_URL} ..."
curl -fsSL "$TAR_URL" -o "${TMP_ROOT}/workbench.tar.gz"
tar -xzf "${TMP_ROOT}/workbench.tar.gz" -C "$TMP_ROOT"

REPO_DIR="$(find "$TMP_ROOT" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
if [ -z "$REPO_DIR" ]; then
  echo "Failed to locate extracted repository directory." >&2
  exit 1
fi

HAS_TIER=0
for arg in "$@"; do
  if [ "$arg" = "--tier" ] || [[ "$arg" == --tier=* ]]; then
    HAS_TIER=1
    break
  fi
done
SKILL_ARGS=()
if [ ! -d "${HOME}/.agents/skills/editing-workbench" ]; then
  SKILL_ARGS+=(--sync-skill)
fi
if [ "$HAS_TIER" -eq 1 ]; then
  bash "${REPO_DIR}/scripts/setup.sh" --install-copy --install-plugin "${SKILL_ARGS[@]}" "$@"
else
  bash "${REPO_DIR}/scripts/setup.sh" --plugin-only --install-copy --install-plugin "${SKILL_ARGS[@]}" "$@"
fi
echo ""
echo "[OpenEdit] 工作台插件本体安装完成！请打开 Antigravity -> 左侧边栏「视频工作台」，面板将自动检测电脑配置并引导一键下载推荐组合（或按需连接 Colab / Flow）。"
