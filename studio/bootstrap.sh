#!/usr/bin/env bash
# Tela Studio v0.3.8 — Linux bootstrap (bilingual console output).
# Finds a usable Python (>=3.9), prepares dependencies, discovers the native
# tela engine (env TELA_EXE / TELA_ROOT win), then starts run_tela.py.
set -u

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STUDIO_DIR="$ROOT_DIR/studio"
cd "$ROOT_DIR" || exit 1

say() { printf '%s\n' "$*"; }

say "============================================================"
say "  Tela Studio 启动引导 / Linux bootstrap"
say "============================================================"

# ---------------------------------------------------------------------------
# 1. Locate a working Python interpreter.
# ---------------------------------------------------------------------------
python_ok() {
    [ -n "${1:-}" ] || return 1
    "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1
}

deps_ok() {
    "$1" -c 'import fastapi, uvicorn, multipart, requests, modelscope, huggingface_hub' >/dev/null 2>&1
}

pip_ok() {
    "$1" -m pip --version >/dev/null 2>&1
}

# A Python is usable when it already has the UI deps, or can install them.
python_usable() {
    python_ok "$1" && { deps_ok "$1" || pip_ok "$1"; }
}

PY_BIN=""
for cand in \
    "${PYTHON_BIN:-}" \
    "${ROOT_DIR}/.venv/bin/python" \
    python3.12 python3.11 python3.10 python3.9 python3 python
do
    if command -v "$cand" >/dev/null 2>&1; then
        resolved="$(command -v "$cand")"
        if python_usable "$resolved"; then
            PY_BIN="$resolved"
            break
        fi
    fi
done

if [ -z "$PY_BIN" ]; then
    say "未找到 Python 3.9+ / Python 3.9+ not found."
    say "请安装后重试 / Please install it first: sudo apt install python3 python3-venv python3-pip"
    exit 1
fi
say "✓ Python: $PY_BIN ($($PY_BIN -V 2>&1))"

# ---------------------------------------------------------------------------
# 2. Prepare dependencies (venv when available, otherwise an isolated --target dir).
# ---------------------------------------------------------------------------
export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
if ! deps_ok "$PY_BIN"; then
    say "正在安装界面依赖 / Installing UI dependencies..."
    # Use an isolated --target directory: works on Debian/Ubuntu systems whose
    # Python has no ensurepip/venv module, and never touches system packages.
    DEPS_DIR="$ROOT_DIR/.deps"
    mkdir -p "$DEPS_DIR"
    export PYTHONPATH="$DEPS_DIR:$PYTHONPATH"
    PIP_CMD=("$PY_BIN" -m pip install --target "$DEPS_DIR" -r "$ROOT_DIR/requirements.txt")

    if ! "${PIP_CMD[@]}" -i https://pypi.tuna.tsinghua.edu.cn/simple >/dev/null 2>&1; then
        say "镜像源不可用，切换官方 PyPI / Mirror failed, retrying official PyPI..."
        "${PIP_CMD[@]}" || {
            say "依赖安装失败 / Dependency installation failed."
            exit 1
        }
    fi
fi

# ---------------------------------------------------------------------------
# 3. Discover the native tela engine.
# ---------------------------------------------------------------------------
TELA_NAME="tela"
TELA_FOUND=""
if [ -n "${TELA_EXE:-}" ] && [ -f "$TELA_EXE" ]; then
    TELA_FOUND="$TELA_EXE"
fi
if [ -z "$TELA_FOUND" ]; then
    for base in \
        "$ROOT_DIR" \
        "$(dirname "$ROOT_DIR")" \
        "$(dirname "$(dirname "$ROOT_DIR")")" \
        "${HOME:-/root}"
    do
        for cand in \
            "$base/bin/$TELA_NAME" \
            "$base/tela-linux-x86_64/bin/$TELA_NAME" \
            "$base/tela/bin/$TELA_NAME"
        do
            if [ -f "$cand" ]; then
                TELA_FOUND="$cand"
                break 2
            fi
        done
    done
fi
if [ -z "$TELA_FOUND" ] && command -v "$TELA_NAME" >/dev/null 2>&1; then
    TELA_FOUND="$(command -v "$TELA_NAME")"
fi

if [ -n "$TELA_FOUND" ]; then
    [ -x "$TELA_FOUND" ] || chmod +x "$TELA_FOUND" 2>/dev/null || true
    export TELA_EXE="$TELA_FOUND"
    export TELA_ROOT="$(cd "$(dirname "$TELA_FOUND")/.." && pwd)"
    if [ -d "$TELA_ROOT/lib" ]; then
        export LD_LIBRARY_PATH="$TELA_ROOT/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
    say "✓ Tela: $TELA_FOUND ($($TELA_FOUND --version 2>&1 | head -n 1))"
else
    say "⚠ 未发现 tela 引擎，请设置 TELA_ROOT / TELA_EXE 或把 tela-linux-x86_64 放在相邻目录。"
    say "  No tela engine found; set TELA_ROOT / TELA_EXE or place tela-linux-x86_64 nearby."
fi

say "启动工作台 / Starting Tela Studio..."
cd "$ROOT_DIR" || exit 1
exec "$PY_BIN" "$ROOT_DIR/run_tela.py" "$@"
