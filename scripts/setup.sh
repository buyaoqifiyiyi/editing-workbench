#!/usr/bin/env bash
# One-command fresh-Mac/POSIX setup for OpenEdit Engine (core, ai, full, gpu-heavy).
set -euo pipefail

TIER="ai"
PLUGIN_ONLY=0
HF_MIRROR=0
WITH_ACESTEP=0
DRY_RUN=0
SYNC_SKILL=0
INSTALL_PLUGIN=0
INSTALL_COPY=0
PLUGINS_DIR="${HOME}/.gemini/config/plugins"
VENV_DIR="${HOME}/OpenEditEngine/venv"
TOOLS_DIR="${HOME}/OpenEditTools"
ENGINE_DIR="${HOME}/OpenEditEngine"

usage() {
  cat <<'EOF'
Usage: ./scripts/setup.sh [options]
  --tier core|ai|full|gpu-heavy   Install tier (default: ai)
  --plugin-only                   Install only the lightweight Antigravity workbench plugin (skip binaries/models)
  --hf-mirror                     Use https://hf-mirror.com for Hugging Face downloads
  --with-acestep                  Also install isolated ACE-Step 1.5 (MIT) local music venv & checkpoints
  --dry-run                       Print plan and detect existing tools without downloading
  --sync-skill                    Copy editing-workbench Skill template to ~/.agents/skills (and ~/.gemini/config/skills if present)
  --install-plugin                Install Antigravity core plugin into ~/.gemini/config/plugins/editing-workbench
  --plugins-dir PATH              Override Antigravity plugins directory (default: ~/.gemini/config/plugins)
  --install-copy                  Install package as copy instead of editable (-e)
  --venv-dir PATH                 Override Python venv directory (default: ~/OpenEditEngine/venv)
  --tools-dir PATH                Override OpenEditTools directory (default: ~/OpenEditTools)
  --engine-dir PATH               Override OpenEditEngine state directory (default: ~/OpenEditEngine)
  -h, --help                      Show this help message
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --tier)
      [ "$#" -ge 2 ] || { echo "Missing value for --tier" >&2; exit 2; }
      TIER="$2"; shift 2 ;;
    --plugin-only)
      PLUGIN_ONLY=1; shift ;;
    --hf-mirror)
      HF_MIRROR=1; shift ;;
    --with-acestep)
      WITH_ACESTEP=1; shift ;;
    --dry-run)
      DRY_RUN=1; shift ;;
    --sync-skill)
      SYNC_SKILL=1; shift ;;
    --install-plugin)
      INSTALL_PLUGIN=1; shift ;;
    --plugins-dir)
      [ "$#" -ge 2 ] || { echo "Missing value for --plugins-dir" >&2; exit 2; }
      PLUGINS_DIR="$2"; shift 2 ;;
    --install-copy)
      INSTALL_COPY=1; shift ;;
    --venv-dir)
      [ "$#" -ge 2 ] || { echo "Missing value for --venv-dir" >&2; exit 2; }
      VENV_DIR="$2"; shift 2 ;;
    --tools-dir)
      [ "$#" -ge 2 ] || { echo "Missing value for --tools-dir" >&2; exit 2; }
      TOOLS_DIR="$2"; shift 2 ;;
    --engine-dir)
      [ "$#" -ge 2 ] || { echo "Missing value for --engine-dir" >&2; exit 2; }
      ENGINE_DIR="$2"; shift 2 ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

case "$TIER" in
  core|ai|full|gpu-heavy) ;;
  *) echo "Invalid tier: $TIER (choose from core, ai, full, gpu-heavy)" >&2; exit 2 ;;
esac

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd -P)"

check_py312() {
  local cand="$1"
  [ -x "$cand" ] || return 1
  "$cand" -I -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)" >/dev/null 2>&1
}

find_python312() {
  local cands=(
    "$(command -v python3.12 2>/dev/null || true)"
    "/opt/homebrew/bin/python3.12"
    "/opt/homebrew/opt/python@3.12/bin/python3.12"
    "/usr/local/bin/python3.12"
    "/usr/local/opt/python@3.12/bin/python3.12"
    "$(command -v python3 2>/dev/null || true)"
  )
  local cand
  for cand in "${cands[@]}"; do
    if [ -n "$cand" ] && check_py312 "$cand"; then
      echo "$cand"
      return 0
    fi
  done
  return 1
}

VENV_PY="$VENV_DIR/bin/python"
if [ "$PLUGIN_ONLY" -eq 1 ]; then
  INSTALL_PLUGIN=1
fi
EXTRAS=".[all]"
if [ "$PLUGIN_ONLY" -eq 1 ] || [ "$TIER" = "core" ]; then
  EXTRAS=".[mcp]"
fi

if [ "$PLUGIN_ONLY" -eq 1 ]; then
  echo "[OpenEdit Setup] Repo: $REPO_ROOT | Mode: plugin-only | Venv: $VENV_DIR | Tools: $TOOLS_DIR"
else
  echo "[OpenEdit Setup] Repo: $REPO_ROOT | Tier: $TIER | Venv: $VENV_DIR | Tools: $TOOLS_DIR"
fi

BASE_PY=""
if [ ! -x "$VENV_PY" ]; then
  BASE_PY="$(find_python312 || true)"
  if [ -z "$BASE_PY" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[DryRun] Would install python@3.12 via Homebrew"
    elif command -v brew >/dev/null 2>&1; then
      echo "[OpenEdit Setup] Installing python@3.12 via Homebrew..."
      brew install python@3.12
      BASE_PY="$(find_python312 || true)"
    fi
    if [ -z "$BASE_PY" ] && [ "$DRY_RUN" -eq 0 ]; then
      echo "64-bit Python 3.12 not found. Install it (e.g. 'brew install python@3.12') and rerun." >&2
      exit 1
    fi
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[DryRun] Would create Python 3.12 venv at $VENV_DIR"
  else
    mkdir -p "$(dirname "$VENV_DIR")"
    "$BASE_PY" -m venv "$VENV_DIR"
  fi
fi

if [ "$PLUGIN_ONLY" -eq 0 ] && { [ -z "${OPENEDIT_FFMPEG:-}" ] || [ -z "${OPENEDIT_FFPROBE:-}" ]; }; then
  if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[DryRun] Would install ffmpeg via Homebrew"
    elif command -v brew >/dev/null 2>&1; then
      echo "[OpenEdit Setup] Installing ffmpeg via Homebrew..."
      brew install ffmpeg
    else
      echo "Warning: ffmpeg/ffprobe not found; install them (e.g. 'brew install ffmpeg') or set OPENEDIT_FFMPEG/OPENEDIT_FFPROBE." >&2
    fi
  fi
fi

INSTALL_MODE="editable"
if [ "$INSTALL_COPY" -eq 1 ]; then
  INSTALL_MODE="copy"
fi

if [ "$PLUGIN_ONLY" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    PIP_FLAGS="-e "
    [ "$INSTALL_COPY" -eq 1 ] && PIP_FLAGS=""
    echo "[DryRun] Would install plugin-only package: \"$VENV_PY\" -m pip install ${PIP_FLAGS}${EXTRAS}"
  else
    "$VENV_PY" -I -m pip install --upgrade pip
    PIP_FLAG="-e"
    [ "$INSTALL_COPY" -eq 1 ] && PIP_FLAG="--upgrade"
    (cd "$REPO_ROOT" && "$VENV_PY" -I -m pip install "$PIP_FLAG" "$EXTRAS")
  fi
else
  BOOT_ARGS=(--tier "$TIER" --tools-dir "$TOOLS_DIR" --engine-dir "$ENGINE_DIR")
  if [ "$HF_MIRROR" -eq 1 ]; then
    BOOT_ARGS+=(--hf-endpoint "https://hf-mirror.com")
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    PIP_FLAGS="-e "
    [ "$INSTALL_COPY" -eq 1 ] && PIP_FLAGS=""
    echo "[DryRun] Would install package: \"$VENV_PY\" -m pip install ${PIP_FLAGS}${EXTRAS}"
    BOOT_ARGS+=(--dry-run)
  fi

  BOOTSTRAP_PY=""
  if [ -x "$VENV_PY" ]; then
    BOOTSTRAP_PY="$VENV_PY"
  else
    BOOTSTRAP_PY="$BASE_PY"
  fi

  if [ -n "$BOOTSTRAP_PY" ]; then
    "$BOOTSTRAP_PY" -I -B - "${REPO_ROOT}/src" "$EXTRAS" "$INSTALL_MODE" "${BOOT_ARGS[@]}" <<'PYEOF'
import importlib.util
from pathlib import Path
import subprocess
import sys

src = Path(sys.argv[1])
extras, mode = sys.argv[2:4]
args = sys.argv[4:]
sys.path[:0] = [str(src / 'openedit_engine/runtime/scripts'), str(src)]
import bootstrap_tools

def install_engine():
    pip = [sys.executable, '-I', '-m', 'pip', 'install']
    subprocess.run([*pip, '--upgrade', 'pip'], cwd=src.parent)
    editable = ['-e'] if mode == 'editable' else ['--upgrade']
    subprocess.run([*pip, *editable, extras], cwd=src.parent, check=True)

before_switch = None
if '--dry-run' not in args:
    if importlib.util.find_spec('PIL') is None:
        install_engine()
    else:
        before_switch = install_engine
sys.exit(bootstrap_tools.main(args, _before_switch=before_switch))
PYEOF
  else
    echo "[DryRun] Would run bootstrap: openedit bootstrap ${BOOT_ARGS[*]}"
  fi

  if [ "$WITH_ACESTEP" -eq 1 ] && [ "$TIER" != "gpu-heavy" ]; then
    ACE_ARGS=(--only acestep --tools-dir "$TOOLS_DIR" --engine-dir "$ENGINE_DIR")
    if [ "$HF_MIRROR" -eq 1 ]; then
      ACE_ARGS+=(--hf-endpoint "https://hf-mirror.com")
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
      ACE_ARGS+=(--dry-run)
    fi
    if [ -n "$BOOTSTRAP_PY" ]; then
      "$BOOTSTRAP_PY" -I -B - "${REPO_ROOT}/src" "${ACE_ARGS[@]}" <<'PYEOF'
from pathlib import Path
import sys
src = Path(sys.argv[1])
sys.path[:0] = [str(src / 'openedit_engine/runtime/scripts'), str(src)]
import bootstrap_tools
sys.exit(bootstrap_tools.main(sys.argv[2:]))
PYEOF
    else
      echo "[DryRun] Would run bootstrap: openedit bootstrap ${ACE_ARGS[*]}"
    fi
  fi

  if [ "$DRY_RUN" -eq 0 ]; then
    echo "[OpenEdit Setup] Running openedit doctor..."
    REPORT="$(OPENEDIT_CRAFT_TOOLS_DIR="$TOOLS_DIR" "$VENV_PY" -I -m openedit_engine doctor)"
    printf '%s\n' "$REPORT"
    printf '%s' "$REPORT" | "$VENV_PY" -I -c "import json, sys; d = json.load(sys.stdin); raise SystemExit(0 if d.get('status') == 'ready' else 1)"
  fi
fi

if [ "$SYNC_SKILL" -eq 1 ]; then
  SRC_SKILL="${REPO_ROOT}/adapters/skills/editing-workbench"
  DST_ROOTS=("${HOME}/.agents/skills/editing-workbench")
  if [ -d "${HOME}/.gemini/config/skills" ]; then
    DST_ROOTS+=("${HOME}/.gemini/config/skills/editing-workbench")
  fi
  for DST_SKILL in "${DST_ROOTS[@]}"; do
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[DryRun] Would copy Skill template '$SRC_SKILL' -> '$DST_SKILL'"
    else
      mkdir -p "$DST_SKILL"
      cp -f "$SRC_SKILL/SKILL.md" "$DST_SKILL/SKILL.md"
      rm -rf "$DST_SKILL/agents" "$DST_SKILL/modules"
      cp -R "$SRC_SKILL/agents" "$DST_SKILL/agents"
      cp -R "$SRC_SKILL/modules" "$DST_SKILL/modules"
      echo "[OpenEdit Setup] Synced Skill template to $DST_SKILL"
    fi
  done
fi

if [ "$INSTALL_PLUGIN" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[DryRun] Would install Antigravity core plugin to ${PLUGINS_DIR}/editing-workbench"
  else
    "$VENV_PY" -I -m openedit_engine extensions install-core-plugin \
      --plugins-dir "$PLUGINS_DIR" \
      --python "$VENV_PY" \
      --tools-dir "$TOOLS_DIR" \
      --engine-dir "$ENGINE_DIR"
  fi
fi

if [ "$PLUGIN_ONLY" -eq 1 ] && [ "$DRY_RUN" -eq 0 ]; then
  echo "[OpenEdit Setup] 工作台插件本体已安装！请重启或打开 Antigravity -> 左侧边栏「视频工作台」，面板会自动检测本机配置并推荐组合，点击「一键采用推荐组合」即可自动下载安装。"
fi

echo "[OpenEdit Setup] MCP binary: ${VENV_DIR}/bin/openedit-mcp"
