#!/usr/bin/env bash
# Version: 0.1.47
(
  set -uo pipefail
  trap 'echo "ERROR on line $LINENO (command: $BASH_COMMAND)" >&2' ERR
  SCRIPT_VERSION="0.1.47"

  WIN_USER="${WIN_USER:-billt}"
  WIN_HOST="${WIN_HOST:-192.168.0.224}"
  WIN_COOKIE_PATH="C:/Users/${WIN_USER}/Downloads/ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app_cookies.txt"

  HA_USER="${HA_USER:-billt}"
  HA_HOST="${HA_HOST:-homeassistant.local}"
  HA_SSH_PORT="${HA_SSH_PORT:-22}"
  HA_ADDON_SLUG="${HA_ADDON_SLUG:-}"
  HA_API_TOKEN="${HA_API_TOKEN:-}"
  HA_UPDATE=0

  for arg in "$@"; do
    case "${arg}" in
      --haupdate)
        HA_UPDATE=1
        ;;
      -h|--help)
        echo "Usage: bash sh/getlatest.sh [--haupdate]"
        echo "  --haupdate   Reload HA store, back up Soil Monitor first, and update it via ha CLI"
        exit 0
        ;;
      *)
        echo "FAILED: Unknown option '${arg}'. Usage: bash sh/getlatest.sh [--haupdate]" >&2
        exit 1
        ;;
    esac
  done

  if [ "${HA_UPDATE}" -eq 1 ]; then
    TOTAL_STEPS=6
  else
    TOTAL_STEPS=5
  fi

  if [ "${WIN_USER}" = "<REDACTED>" ] || [ "${WIN_HOST}" = "<REDACTED>" ]; then
    echo "FAILED: Set WIN_USER and WIN_HOST in getlatest.sh (or export WIN_USER / WIN_HOST)." >&2
    exit 1
  fi

  APP_URL="https://ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app"
  LOCAL_CACHE="${HOME}/.cache/soilnode_studio"
  COOKIE_FILE="${HOME}/.cache/soilnode_cookies.txt"
  ADDON_REPO_DIR="$(pwd)"

  mkdir -p "${LOCAL_CACHE}" "$(dirname "${COOKIE_FILE}")"
  echo "Yard Soil Monitor sync script (sh/getlatest.sh v${SCRIPT_VERSION})"

  echo "[1/${TOTAL_STEPS}] Fetching cookies from Windows (${WIN_USER}@${WIN_HOST})..."
  if ! scp -o ConnectTimeout=5 "${WIN_USER}@${WIN_HOST}:${WIN_COOKIE_PATH}" "${COOKIE_FILE}"; then
    echo "FAILED: scp could not reach ${WIN_HOST}." >&2
    exit 1
  fi
  chmod 600 "${COOKIE_FILE}"

  fetch_with_retry() {
    local url="$1"
    local out_file="$2"
    local max_attempts=4
    local attempt=1
    while [ "${attempt}" -le "${max_attempts}" ]; do
      if curl -fsSL --http1.1 --connect-timeout 10 --max-time 30 -b "${COOKIE_FILE}" "${url}" -o "${out_file}"; then
        return 0
      fi
      if [ "${attempt}" -lt "${max_attempts}" ]; then
        echo "  Retry ${attempt}/${max_attempts} for ${url##*/}..." >&2
        sleep $((attempt * 2))
      fi
      attempt=$((attempt + 1))
    done
    return 1
  }

  echo "[2/${TOTAL_STEPS}] Downloading release_files.txt..."
  if ! fetch_with_retry "${APP_URL}/raw/release_files.txt" "${LOCAL_CACHE}/release_files.txt"; then
    echo "FAILED: Could not fetch ${APP_URL}/raw/release_files.txt." >&2
    exit 1
  fi
  echo "  Downloaded: ${LOCAL_CACHE}/release_files.txt"

  if grep -qi "<html" "${LOCAL_CACHE}/release_files.txt"; then
    echo "FAILED: Got HTML login page instead of release_files.txt (cookie expired)." >&2
    exit 1
  fi

  echo "[3/${TOTAL_STEPS}] Downloading unique files listed in release_files.txt..."
  mapfile -t FILES < <(grep -vE '^\s*$|^\[v' "${LOCAL_CACHE}/release_files.txt" | awk '!seen[$0]++')

  for rel_path in "${FILES[@]}"; do
    [[ "${rel_path}" == "ha_addon/soil_monitor/build.yaml" ]] && continue
    dest="${LOCAL_CACHE}/${rel_path}"
    mkdir -p "$(dirname "${dest}")"
    if ! fetch_with_retry "${APP_URL}/raw/${rel_path}" "${dest}"; then
      echo "FAILED: Could not download ${rel_path} after 4 attempts" >&2
      exit 1
    fi
    echo "  Downloaded: ${dest}"
  done

  echo "[4/${TOTAL_STEPS}] Building & running latest install_soil_monitor_addon.sh..."
  INSTALLER="${LOCAL_CACHE}/install_soil_monitor_addon.sh"
  python3 - "${LOCAL_CACHE}/ha_addon/soil_monitor" "${INSTALLER}" <<'PYEOF'
import pathlib, sys

src_root = pathlib.Path(sys.argv[1])
out_sh = pathlib.Path(sys.argv[2])
lines = [
    "#!/usr/bin/env bash",
    "set -euo pipefail",
    "echo 'Refreshing soil_monitor/ HA Add-on files cleanly...'",
    "rm -rf soil_monitor",
    "",
]
for p in sorted(src_root.rglob("*")):
    if p.is_file() and p.name != "build.yaml":
        rel = p.relative_to(src_root.parent).as_posix()
        lines.append(f'mkdir -p "{pathlib.Path(rel).parent.as_posix()}"')
        lines.append(f"cat <<'EOF_SOIL_MONITOR_FILE' > \"{rel}\"")
        lines.append(p.read_text(encoding="utf-8").rstrip("\r\n"))
        lines.append("EOF_SOIL_MONITOR_FILE")
        lines.append("")
lines.append("chmod +x soil_monitor/run.sh")
out_sh.write_text("\n".join(lines) + "\n", encoding="utf-8")
PYEOF

  chmod +x "${INSTALLER}"
  cd "${ADDON_REPO_DIR}" || exit 1
  bash "${INSTALLER}"

  if [ -f "${LOCAL_CACHE}/sh/getlatest.sh" ]; then
    mkdir -p "${ADDON_REPO_DIR}/sh"
    python3 - "${LOCAL_CACHE}/sh/getlatest.sh" "${ADDON_REPO_DIR}/sh/getlatest.sh" \
      "${WIN_USER}" "${WIN_HOST}" "${HA_USER}" "${HA_HOST}" <<'PYEOF'
import pathlib, sys

src, dst, win_u, win_h, ha_u, ha_h = sys.argv[1:7]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = text.replace('WIN_USER="${WIN_USER:-billt}"', f'WIN_USER="${{WIN_USER:-{win_u}}}"')
text = text.replace('WIN_HOST="${WIN_HOST:-192.168.0.224}"', f'WIN_HOST="${{WIN_HOST:-{win_h}}}"')
text = text.replace('HA_USER="${HA_USER:-root}"', f'HA_USER="${{HA_USER:-{ha_u}}}"')
text = text.replace('HA_HOST="${HA_HOST:-homeassistant.local}"', f'HA_HOST="${{HA_HOST:-{ha_h}}}"')
pathlib.Path(dst).write_text(text, encoding="utf-8")
PYEOF
    chmod +x "${ADDON_REPO_DIR}/sh/getlatest.sh"
    echo "  Updated: ${ADDON_REPO_DIR}/sh/getlatest.sh"
  fi

  VERSION=$(sed -nE "s/^version:[[:space:]]*[\"']?([^\"'# ]+).*/\1/p" soil_monitor/config.yaml | head -n 1)
  if [ -z "${VERSION}" ]; then
    echo "FAILED: Could not read version from soil_monitor/config.yaml" >&2
    exit 1
  fi
  TAG="v${VERSION}"

  echo "[5/${TOTAL_STEPS}] Committing, tagging (${TAG}), and pushing soil_monitor/ to GitHub..."
  git add -A soil_monitor
  if git diff --cached --quiet -- soil_monitor; then
    echo "No changes in soil_monitor/ to commit."
  else
    git commit -m "Yard Soil Monitor ${TAG}"
    git pull --rebase --autostash origin main
    git push origin main
  fi

  if ! git rev-parse -q --verify "refs/tags/${TAG}" >/dev/null; then
    git tag -a "${TAG}" -m "Yard Soil Monitor ${TAG}"
  fi
  git push origin "${TAG}"

  if [ "${HA_UPDATE}" -ne 1 ]; then
    echo "Done! Pushed and tagged ${TAG}. (Pass --haupdate to also back up and update Home Assistant.)"
    exit 0
  fi

  run_ha() {
    if command -v ha >/dev/null 2>&1; then
      if [ -n "${HA_API_TOKEN:-}" ] && [ -z "${SUPERVISOR_TOKEN:-}" ]; then
        SUPERVISOR_TOKEN="${HA_API_TOKEN}" ha "$@"
      else
        ha "$@"
      fi
      return $?
    fi
    local ha_cmd="ha"
    local arg escaped
    for arg in "$@"; do
      escaped=${arg//\'/\'\\\'\'}
      ha_cmd+=" '${escaped}'"
    done
    local tok_esc=""
    if [ -n "${HA_API_TOKEN:-}" ]; then
      tok_esc=${HA_API_TOKEN//\'/\'\\\'\'}
    fi
    local remote_sh=""
    if [ -n "${tok_esc}" ]; then
      remote_sh+="export SUPERVISOR_TOKEN='${tok_esc}'; "
    fi
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ]; then '
    remote_sh+='for f in /etc/profile.d/*.sh /etc/environment; do [ -r "$f" ] && . "$f" >/dev/null 2>&1 || true; done; '
    remote_sh+='for f in /run/s6/container_environment/SUPERVISOR_TOKEN /etc/s6/container_environment/SUPERVISOR_TOKEN; do '
    remote_sh+='if [ -r "$f" ]; then export SUPERVISOR_TOKEN="$(cat "$f")"; break; fi; done; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ] && command -v sudo >/dev/null 2>&1; then '
    remote_sh+='for f in /run/s6/container_environment/SUPERVISOR_TOKEN /etc/s6/container_environment/SUPERVISOR_TOKEN; do '
    remote_sh+='if tok="$(sudo -n cat "$f" 2>/dev/null)" && [ -n "$tok" ]; then export SUPERVISOR_TOKEN="$tok"; break; fi; done; fi; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ] && [ -r /etc/profile ] && ! grep -qE "exec[[:space:]]+sudo" /etc/profile; then '
    remote_sh+='. /etc/profile >/dev/null 2>&1 || true; fi; '
    remote_sh+='fi; '
    remote_sh+="${ha_cmd}"
    local wrapped=${remote_sh//\'/\'\\\'\'}
    ssh -p "${HA_SSH_PORT}" -o ConnectTimeout=8 "${HA_USER}@${HA_HOST}" "sh -c '${wrapped}'"
  }

  lookup_soil_addon() {
    local raw_json="$1"
    python3 - "${HA_ADDON_SLUG}" "${raw_json}" <<'PYEOF'
import json, sys

requested_slug = (sys.argv[1] or "").strip()
try:
    payload = json.loads(sys.argv[2])
except Exception:
    sys.exit(2)

data = payload.get("data", payload)
if isinstance(data, dict):
    if isinstance(data.get("apps"), list):
        addons = data["apps"]
    else:
        addons = data.get("addons", data)
else:
    addons = data
if not isinstance(addons, list):
    sys.exit(2)

match = None
if requested_slug:
    for item in addons:
        if item.get("slug") == requested_slug:
            match = item
            break
else:
    candidates = [
        item for item in addons
        if str(item.get("slug", "")).endswith("_soil_monitor")
        or item.get("slug") in ("soil_monitor", "local_soil_monitor")
    ]
    candidates.sort(key=lambda x: (x.get("slug") == "local_soil_monitor", x.get("slug", "")))
    if candidates:
        match = candidates[0]

if not match:
    sys.exit(1)

print(
    "\t".join([
        str(match.get("slug", "")),
        str(match.get("version", "")),
        str(match.get("version_latest", "")),
        "true" if match.get("update_available") else "false",
    ])
)
PYEOF
  }

  echo "[6/6] Checking Home Assistant for updates, backing up, and updating (${HA_USER}@${HA_HOST})..."
  HA_APPS_CMD="addons"
  HA_BACKUP_FLAG="--addons"
  if run_ha apps --help >/dev/null 2>&1; then
    HA_APPS_CMD="apps"
    HA_BACKUP_FLAG="--apps"
  fi

  ADDON_SLUG=""
  CUR_VERSION=""
  LATEST_VERSION=""
  UPDATE_AVAILABLE="false"

  for attempt in 1 2 3; do
    echo "  (${attempt}/3) Reloading HA store (ha store reload)..."
    if ! run_ha store reload >/dev/null; then
      echo "FAILED: Could not run 'ha store reload' on ${HA_USER}@${HA_HOST}:${HA_SSH_PORT}." >&2
      echo "  Verify the Home Assistant SSH add-on is running, key auth works, and SUPERVISOR_TOKEN is accessible." >&2
      exit 1
    fi

    if ! ADDONS_JSON="$(run_ha "${HA_APPS_CMD}" list --raw-json)"; then
      echo "FAILED: Could not query installed apps via 'ha ${HA_APPS_CMD} list --raw-json'." >&2
      exit 1
    fi

    if INFO_LINE="$(lookup_soil_addon "${ADDONS_JSON}")"; then
      IFS=$'\t' read -r ADDON_SLUG CUR_VERSION LATEST_VERSION UPDATE_AVAILABLE <<< "${INFO_LINE}"
    else
      echo "FAILED: Yard Soil Monitor is not installed on ${HA_HOST} (set HA_ADDON_SLUG if customized)." >&2
      exit 1
    fi

    if [ "${CUR_VERSION}" = "${VERSION}" ] && [ "${UPDATE_AVAILABLE}" != "true" ]; then
      echo "  Soil Monitor (${ADDON_SLUG}) is already on v${VERSION}."
      echo "Done! Pushed and verified ${TAG}."
      exit 0
    fi

    if [ "${UPDATE_AVAILABLE}" = "true" ] && { [ "${LATEST_VERSION}" = "${VERSION}" ] || [ "${attempt}" -eq 3 ]; }; then
      break
    fi

    if [ "${attempt}" -lt 3 ]; then
      echo "  Waiting 3s for GitHub store metadata to reflect ${VERSION} (saw latest=${LATEST_VERSION})..."
      sleep 3
    fi
  done

  if [ "${UPDATE_AVAILABLE}" != "true" ]; then
    echo "WARNING: HA Supervisor shows no update for ${ADDON_SLUG} (installed=${CUR_VERSION}, latest=${LATEST_VERSION}, pushed=${VERSION})." >&2
    exit 1
  fi

  BACKUP_NAME="soil_monitor_pre_${TAG}_$(date +%Y%m%d_%H%M%S)"
  echo "  Creating backup first: ${BACKUP_NAME} (${HA_BACKUP_FLAG} ${ADDON_SLUG})..."
  if ! run_ha backups new --name "${BACKUP_NAME}" "${HA_BACKUP_FLAG}" "${ADDON_SLUG}"; then
    echo "FAILED: Backup failed — aborting update before modifying ${ADDON_SLUG}." >&2
    exit 1
  fi

  echo "  Updating ${ADDON_SLUG} (${CUR_VERSION} -> ${LATEST_VERSION})..."
  if ! run_ha "${HA_APPS_CMD}" update "${ADDON_SLUG}"; then
    echo "FAILED: 'ha ${HA_APPS_CMD} update ${ADDON_SLUG}' failed." >&2
    exit 1
  fi

  echo "Done! Pushed ${TAG}, backed up ${ADDON_SLUG} (${BACKUP_NAME}), and updated to ${LATEST_VERSION}."
)
