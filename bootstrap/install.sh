#!/usr/bin/env bash
# One-line macOS/Linux installer for OpenEdit Video Workbench (core only)
set -euo pipefail

REPO="${OPENEDIT_REPO:-buyaoqifiyiyi/editing-workbench}"
REF="${OPENEDIT_REF:-main}"
TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/openedit-bootstrap.XXXXXX")"
cleanup() {
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

TAR_URL="https://github.com/${REPO}/archive/refs/heads/${REF}.tar.gz"
echo "[OpenEdit] Downloading ${TAR_URL} ..."
curl -fsSL "$TAR_URL" -o "${TMP_ROOT}/workbench.tar.gz"
tar -xzf "${TMP_ROOT}/workbench.tar.gz" -C "$TMP_ROOT"

REPO_DIR="$(find "$TMP_ROOT" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
if [ -z "$REPO_DIR" ]; then
  echo "Failed to locate extracted repository directory." >&2
  exit 1
fi

bash "${REPO_DIR}/scripts/setup.sh" --tier core --install-copy --install-plugin "$@"
echo ""
echo "[OpenEdit] 安装完成！请打开 Antigravity -> 左侧边栏「视频工作台」按需安装扩展。"
