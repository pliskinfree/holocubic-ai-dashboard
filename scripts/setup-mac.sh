#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
REQUESTED_PYTHON="${PYTHON_BIN:-}"
PYTHON_BIN=""
CONFIG_PATH="${PROJECT_DIR}/mac/config.json"
WITH_ORACLE=0
INSTALL_SERVICE=0
INSTALL_HOOKS=0

usage() {
  cat <<'EOF'
Usage: setup-mac.sh [options]

Options:
  --with-oracle      Install the optional OCI SDK
  --install-service  Install and start the per-user LaunchAgent after setup
  --install-hooks    Merge Claude Code and Codex CLI activity hooks
  -h, --help         Show this help

Environment:
  PYTHON_BIN          Python 3.10+ executable (default: python3)
EOF
}

while (($#)); do
  case "$1" in
    --with-oracle) WITH_ORACLE=1 ;;
    --install-service) INSTALL_SERVICE=1 ;;
    --install-hooks) INSTALL_HOOKS=1 ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'setup: unknown option: %s\n' "$1" >&2; exit 1 ;;
  esac
  shift
done

if [[ -n "${REQUESTED_PYTHON}" ]]; then
  command -v "${REQUESTED_PYTHON}" >/dev/null 2>&1 || {
    printf 'setup: Python executable not found: %s\n' "${REQUESTED_PYTHON}" >&2
    exit 1
  }
  PYTHON_BIN="${REQUESTED_PYTHON}"
else
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "${candidate}" >/dev/null 2>&1 \
      && "${candidate}" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
      PYTHON_BIN="${candidate}"
      break
    fi
  done
fi
[[ -n "${PYTHON_BIN}" ]] || {
  printf 'setup: Python 3.10 or newer is required\n' >&2
  exit 1
}

"${PYTHON_BIN}" -m venv "${PROJECT_DIR}/.venv"
"${PROJECT_DIR}/.venv/bin/python" -m pip install --upgrade pip
INSTALL_TARGET="${PROJECT_DIR}"
if ((WITH_ORACLE)); then
  INSTALL_TARGET="${PROJECT_DIR}[oracle]"
fi
"${PROJECT_DIR}/.venv/bin/python" -m pip install --editable "${INSTALL_TARGET}"

if [[ ! -f "${CONFIG_PATH}" ]]; then
  cp "${PROJECT_DIR}/mac/config.example.json" "${CONFIG_PATH}"
  printf 'created %s\n' "${CONFIG_PATH}"
else
  printf 'preserved existing %s\n' "${CONFIG_PATH}"
fi
"${PROJECT_DIR}/.venv/bin/holocubic-dashboard" check-config --config "${CONFIG_PATH}"

if ((INSTALL_HOOKS)); then
  "${PYTHON_BIN}" "${PROJECT_DIR}/scripts/manage-activity-hooks.py" install
fi

if ((INSTALL_SERVICE)); then
  "${PROJECT_DIR}/.venv/bin/holocubic-dashboard" install-service --config "${CONFIG_PATH}"
else
  cat <<EOF

Mac environment is ready.
1. Edit: ${CONFIG_PATH}
2. Test in foreground:
   ${PROJECT_DIR}/.venv/bin/holocubic-dashboard serve --config ${CONFIG_PATH}
3. Install at login when ready:
   ${PROJECT_DIR}/.venv/bin/holocubic-dashboard install-service --config ${CONFIG_PATH}
4. Install Claude Code and Codex CLI activity hooks:
   ${PROJECT_DIR}/scripts/manage-activity-hooks.py install
EOF
fi
