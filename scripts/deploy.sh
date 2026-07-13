#!/usr/bin/env bash
set -euo pipefail

APP_ID="ai_dashboard"
REMOTE_DIR="/sd/apps/${APP_ID}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
PACKAGE_DIR="${PROJECT_DIR}/package"
DEVICE=""
CONFIG=""
LAUNCH=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: deploy.sh --device URL [options]

Upload HoloCubic AI Dashboard through the device DevTools API.

Options:
  --device URL    HoloCubic base URL, for example http://your-holocubic.local
  --config FILE   Upload FILE as /sd/apps/ai_dashboard/config.json
  --launch        Launch ai_dashboard after uploading
  --dry-run       Print the files that would be uploaded without network access
  -h, --help      Show this help

Without --config, an existing device config.json is preserved.
If package/pets exists, generated Petdex GIFs are uploaded as local assets.
EOF
}

die() {
  printf 'deploy: %s\n' "$*" >&2
  exit 1
}

while (($#)); do
  case "$1" in
    --device)
      (($# >= 2)) || die "--device requires a URL"
      DEVICE="$2"
      shift 2
      ;;
    --config)
      (($# >= 2)) || die "--config requires a file"
      CONFIG="$2"
      shift 2
      ;;
    --launch)
      LAUNCH=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "unknown option: $1"
      ;;
  esac
done

[[ -n "${DEVICE}" ]] || die "--device is required"
[[ "${DEVICE}" == http://* || "${DEVICE}" == https://* ]] || die "--device must start with http:// or https://"
DEVICE="${DEVICE%/}"
command -v curl >/dev/null 2>&1 || die "curl is required"

PUBLIC_FILES=(app.info config.example.json info.html main.lua)
for name in "${PUBLIC_FILES[@]}"; do
  [[ -f "${PACKAGE_DIR}/${name}" ]] || die "missing package file: ${name}"
done
[[ ! -e "${PACKAGE_DIR}/config.json" || -n "${CONFIG}" ]] || \
  printf 'deploy: package/config.json is local-only and will not be uploaded without --config\n' >&2

if [[ -n "${CONFIG}" ]]; then
  [[ -f "${CONFIG}" ]] || die "config file not found: ${CONFIG}"
fi

upload_file() {
  local source="$1"
  local remote_name="$2"
  local size
  size="$(wc -c < "${source}" | tr -d '[:space:]')"
  printf 'upload %-20s -> %s/%s (%s bytes)\n' "$(basename -- "${source}")" "${REMOTE_DIR}" "${remote_name}" "${size}"
  if ((DRY_RUN)); then
    return
  fi
  curl --fail-with-body --silent --show-error \
    --request PUT \
    --header 'Content-Type: application/octet-stream' \
    --data-binary "@${source}" \
    "${DEVICE}/devtools/api/upload?path=${REMOTE_DIR}/${remote_name}&offset=0&total=${size}" \
    >/dev/null
}

ensure_remote_dir() {
  local path="$1"
  if ((DRY_RUN)); then
    printf 'ensure %s\n' "${path}"
    return
  fi
  if ! curl --fail --silent --output /dev/null \
    "${DEVICE}/devtools/api/stat?path=${path}"; then
    printf 'create %s\n' "${path}"
    curl --fail-with-body --silent --show-error \
      --request POST \
      "${DEVICE}/devtools/api/mkdir?path=${path}" \
      >/dev/null
  fi
}

if ((!DRY_RUN)); then
  if ! curl --fail --silent --output /dev/null \
    "${DEVICE}/devtools/api/stat?path=${REMOTE_DIR}"; then
    printf 'create %s\n' "${REMOTE_DIR}"
    curl --fail-with-body --silent --show-error \
      --request POST \
      "${DEVICE}/devtools/api/mkdir?path=${REMOTE_DIR}" \
      >/dev/null
  fi
fi

for name in "${PUBLIC_FILES[@]}"; do
  upload_file "${PACKAGE_DIR}/${name}" "${name}"
done

if [[ -d "${PACKAGE_DIR}/pets" ]]; then
  ensure_remote_dir "${REMOTE_DIR}/pets"
  for provider in claude codex; do
    if [[ -d "${PACKAGE_DIR}/pets/${provider}" ]]; then
      ensure_remote_dir "${REMOTE_DIR}/pets/${provider}"
      while IFS= read -r source; do
        upload_file "${source}" "pets/${provider}/$(basename -- "${source}")"
      done < <(find "${PACKAGE_DIR}/pets/${provider}" -maxdepth 1 -type f -name '*.gif' -print | sort)
    fi
  done
  if [[ -f "${PACKAGE_DIR}/pets/attribution.json" ]]; then
    upload_file "${PACKAGE_DIR}/pets/attribution.json" "pets/attribution.json"
  fi
else
  printf 'skip optional Petdex assets (run scripts/prepare-petdex-assets.py first)\n'
fi

if [[ -n "${CONFIG}" ]]; then
  upload_file "${CONFIG}" "config.json"
else
  printf 'preserve device config.json (use --config FILE to replace it)\n'
fi

if ((LAUNCH)); then
  if ((DRY_RUN)); then
    printf 'launch %s\n' "${APP_ID}"
  else
    printf 'launch %s\n' "${APP_ID}"
    curl --fail-with-body --silent --show-error \
      --request POST \
      "${DEVICE}/api/system/launch?id=${APP_ID}" \
      >/dev/null
  fi
fi

printf 'deploy complete\n'
