#!/usr/bin/env bash
# Version: 0.1.108

_soilnode_getlatest_main() {
(
  set -uo pipefail
  trap 'echo "ERROR on line $LINENO (command: $BASH_COMMAND)" >&2' ERR
  SCRIPT_VERSION="0.1.108"

  _CALLER_WIN_USER="${WIN_USER:-}"
  _CALLER_WIN_HOST="${WIN_HOST:-}"
  _CALLER_HA_USER="${HA_USER:-}"
  _CALLER_HA_HOST="${HA_HOST:-}"
  _CALLER_HA_SSH_PORT="${HA_SSH_PORT:-}"

  WIN_USER="${WIN_USER:-<REDACTED>}"
  WIN_HOST="${WIN_HOST:-<REDACTED>}"

  HA_USER="${HA_USER:-root}"
  HA_HOST="${HA_HOST:-homeassistant.local}"
  HA_SSH_PORT="${HA_SSH_PORT:-22}"
  HA_ADDON_SLUG="${HA_ADDON_SLUG:-}"
  HA_API_TOKEN="${HA_API_TOKEN:-}"
  HA_USER_PASSWORD="${HA_USER_PASSWORD:-}"
  PARMS_FILE="${PARMS_FILE:-}"
  HA_UPDATE=0
  FORCE_FULL=0

  for arg in "$@"; do
    case "${arg}" in
      --haupdate)
        HA_UPDATE=1
        ;;
      --full)
        FORCE_FULL=1
        ;;
      -h|--help)
        echo "Usage: bash sh/getlatest.sh [--haupdate] [--full]"
        echo "  --haupdate   Reload HA store, back up Soil Monitor first, and update it via ha CLI"
        echo "  --full       Re-download every unique file in release_files.txt (ignore incremental cache)"
        exit 0
        ;;
      *)
        echo "FAILED: Unknown option '${arg}'. Usage: bash sh/getlatest.sh [--haupdate] [--full]" >&2
        exit 1
        ;;
    esac
  done

  if [ "${HA_UPDATE}" -eq 1 ]; then
    TOTAL_STEPS=6
  else
    TOTAL_STEPS=5
  fi

  APP_URL="https://ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app"
  LOCAL_CACHE="${HOME}/.cache/soilnode_studio"
  COOKIE_FILE="${HOME}/.cache/soilnode_cookies.txt"
  USER_PARMS_FILE="${HOME}/.config/soil_monitor/parms.ini"
  LEGACY_SYNC_ENV_FILE="${HOME}/.config/soilnode_studio/sync.env"
  ADDON_REPO_DIR="$(pwd)"

  read_ha_update_from_parms() {
    python3 - "$@" <<'PYEOF'
import pathlib, re, sys

KEYS = (
    "win_user",
    "win_host",
    "ha_user",
    "ha_host",
    "ha_ssh_port",
    "ha_user_password",
    "ha_addon_slug",
    "ha_api_token",
)

KEY_ALIASES = {
    "ha_ip_address": "ha_host",
    "ha_ip": "ha_host",
}

DEFAULT_HA_UPDATE = {
    "win_user": "",
    "win_host": "",
    "ha_user": "root",
    "ha_host": "homeassistant.local",
    "ha_ssh_port": "22",
    "ha_user_password": "",
    "ha_addon_slug": "",
    "ha_api_token": "",
}

def strip_ini_comment(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1]
    m = re.match(r'^([^;#]*?)\s+[;#].*$', s)
    if m:
        s = m.group(1).strip()
    elif s.startswith((";", "#")):
        return ""
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1]
    return s

def read_file_ha(path_obj: pathlib.Path) -> dict[str, str]:
    found: dict[str, str] = {}
    cur_sec = ""
    for line in path_obj.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        st = line.strip()
        if not st or st[0] in (";", "#"):
            continue
        sec_m = re.match(r'^\[([^\]]+)\]', st)
        if sec_m:
            cur_sec = sec_m.group(1).strip().lower()
            continue
        if cur_sec == "ha_update" and "=" in line:
            k, v = line.split("=", 1)
            k_low = KEY_ALIASES.get(k.strip().lower(), k.strip().lower())
            if k_low in KEYS:
                val = strip_ini_comment(v)
                if val and val != "<REDACTED>":
                    found[k_low] = val
    return found

def heal_file_ha(path_obj: pathlib.Path) -> list[str]:
    vals = read_file_ha(path_obj)
    fixes: dict[str, str] = {}
    if vals.get("win_user") == "root" and vals.get("win_host") == "homeassistant.local":
        fixes["win_user"] = ""
        fixes["win_host"] = ""
    if vals.get("ha_user", "").isdigit():
        fixes["ha_user"] = "root"
    if vals.get("ha_host") and vals.get("ha_host") == vals.get("ha_user_password"):
        fixes["ha_host"] = "homeassistant.local"
    if not fixes:
        return []
    lines = path_obj.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True)
    out_lines: list[str] = []
    in_sec = False
    for ln in lines:
        nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
        body = ln[:-len(nl)] if nl else ln
        sm = re.match(r'^\s*\[([^\]]+)\]', body)
        if sm:
            in_sec = sm.group(1).strip().lower() == "ha_update"
            out_lines.append(ln)
            continue
        if in_sec and "=" in body and not body.strip().startswith((";", "#")):
            kp, vp = body.split("=", 1)
            kl = kp.strip().lower()
            if kl in fixes:
                cm = re.search(r'(\s+[;#].*)$', vp)
                comment = cm.group(1) if cm else ""
                repl = fixes[kl]
                out_lines.append(f"{kp.rstrip()} = {repl}{comment}{nl or chr(10)}" if repl else f"{kp.rstrip()} ={comment}{nl or chr(10)}")
                continue
        out_lines.append(ln)
    tmp = path_obj.with_name(f".{path_obj.name}.tmp")
    tmp.write_text("".join(out_lines), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path_obj)
    return [f"{path_obj}: reset corrupted {', '.join(sorted(fixes.keys()))}"]

tpl_arg = sys.argv[1] if len(sys.argv) > 1 else ""
user_arg = sys.argv[2] if len(sys.argv) > 2 else ""
repo_arg = sys.argv[3] if len(sys.argv) > 3 else ""
extra_args = sys.argv[4:]

# Record original modification times before self-healing rewrites so newest edit always wins
healed_notes: list[str] = []
persistent_paths: list[pathlib.Path] = []
orig_mtimes: dict[pathlib.Path, float] = {}
for raw_p in (user_arg, repo_arg, *extra_args):
    if not raw_p:
        continue
    p = pathlib.Path(raw_p).expanduser()
    if p.is_file():
        orig_mtimes[p] = p.stat().st_mtime
        healed_notes.extend(heal_file_ha(p))
        if raw_p in (user_arg, repo_arg):
            persistent_paths.append(p)

# Sort persistent paths (~/.config/soil_monitor/parms.ini vs ./parms.ini) oldest -> newest so latest edit wins
persistent_paths.sort(key=lambda p: orig_mtimes.get(p, 0.0))

ordered_candidates: list[pathlib.Path] = []
if tpl_arg and pathlib.Path(tpl_arg).expanduser().is_file():
    ordered_candidates.append(pathlib.Path(tpl_arg).expanduser())
ordered_candidates.extend(persistent_paths)
for raw_p in extra_args:
    if raw_p and pathlib.Path(raw_p).expanduser().is_file():
        ordered_candidates.append(pathlib.Path(raw_p).expanduser())

merged: dict[str, str] = {}
sources: dict[str, str] = {}
for p in ordered_candidates:
    vals = read_file_ha(p)
    for k_low, val in vals.items():
        merged[k_low] = val
        sources[k_low] = str(p)

# Re-apply any non-template [ha_update] edits from soil_monitor/lib/parms.ini on top
tpl_edited = False
if tpl_arg and pathlib.Path(tpl_arg).expanduser().is_file():
    tpl_p = pathlib.Path(tpl_arg).expanduser()
    for k_low, val in read_file_ha(tpl_p).items():
        if val != DEFAULT_HA_UPDATE.get(k_low, ""):
            merged[k_low] = val
            sources[k_low] = str(tpl_p)
            tpl_edited = True

# Final safety guard in memory
if merged.get("win_user") == "root" and merged.get("win_host") == "homeassistant.local":
    merged.pop("win_user", None)
    merged.pop("win_host", None)
    sources.pop("win_user", None)
    sources.pop("win_host", None)
if merged.get("ha_user", "").isdigit():
    merged.pop("ha_user", None)
    sources.pop("ha_user", None)
if merged.get("ha_host") and merged.get("ha_host") == merged.get("ha_user_password"):
    merged["ha_host"] = "homeassistant.local"

if tpl_edited:
    primary_src = str(pathlib.Path(tpl_arg).expanduser())
else:
    primary_src = (
        sources.get("ha_host")
        or sources.get("ha_user_password")
        or sources.get("win_host")
        or sources.get("win_user")
        or ""
    )
print(primary_src.replace("\r", "").replace("\n", " "))
for k in KEYS:
    print(merged.get(k, "").replace("\r", "").replace("\n", " "))
print(("; ".join(healed_notes)).replace("\r", "").replace("\n", " "))
PYEOF
  }

  save_ha_update_to_parms() {
    python3 - "$@" <<'PYEOF'
import pathlib, re, sys

target = pathlib.Path(sys.argv[1]).expanduser()
updates = {
    "win_user": sys.argv[2],
    "win_host": sys.argv[3],
    "ha_user": sys.argv[4],
    "ha_host": sys.argv[5],
    "ha_ssh_port": sys.argv[6],
    "ha_user_password": sys.argv[7],
    "ha_addon_slug": sys.argv[8],
    "ha_api_token": sys.argv[9],
}

target.parent.mkdir(parents=True, exist_ok=True)
if target.is_file():
    lines = target.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True)
else:
    lines = [
        "; Soil Monitor & sh/getlatest.sh persistent local configuration\n",
        "\n",
        "[ha_update]\n",
    ]

out_lines: list[str] = []
in_sec = False
found_sec = False
written_keys: set[str] = set()

def append_missing(buf: list[str]) -> None:
    for k, v in updates.items():
        if k not in written_keys and v:
            buf.append(f"{k} = {v}\n")
            written_keys.add(k)

for line in lines:
    nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
    body = line[:-len(nl)] if nl else line
    m = re.match(r'^\s*\[([^\]]+)\]\s*(?:[;#].*)?$', body)
    if m:
        if in_sec:
            append_missing(out_lines)
        in_sec = m.group(1).strip().lower() == "ha_update"
        if in_sec:
            found_sec = True
        out_lines.append(line)
        continue
    if in_sec and "=" in body and not body.strip().startswith((";", "#")):
        k_part, v_part = body.split("=", 1)
        kl = k_part.strip().lower()
        if kl in updates and updates[kl]:
            cm = re.search(r'(\s+[;#].*)$', v_part)
            comment = cm.group(1) if cm else ""
            out_lines.append(f"{k_part.rstrip()} = {updates[kl]}{comment}{nl or chr(10)}")
            written_keys.add(kl)
            continue
    out_lines.append(line)

if in_sec:
    append_missing(out_lines)
elif not found_sec:
    if out_lines and not out_lines[-1].endswith("\n"):
        out_lines[-1] += "\n"
    out_lines.append("\n[ha_update]\n")
    append_missing(out_lines)

target.write_text("".join(out_lines), encoding="utf-8")
target.chmod(0o600)
PYEOF
  }

  # Optional legacy fallback from sync.env if someone created it in 0.1.53
  SAVED_WIN_USER=""
  SAVED_WIN_HOST=""
  SAVED_HA_USER=""
  SAVED_HA_HOST=""
  SAVED_HA_SSH_PORT=""
  if [ -f "${LEGACY_SYNC_ENV_FILE}" ]; then
    # shellcheck disable=SC1090
    source "${LEGACY_SYNC_ENV_FILE}" || true
    if [ "${SAVED_WIN_USER}" = "root" ] && [ "${SAVED_WIN_HOST}" = "homeassistant.local" ]; then
      SAVED_WIN_USER=""
      SAVED_WIN_HOST=""
    fi
    if [[ "${SAVED_HA_USER}" =~ ^[0-9]+$ ]]; then
      SAVED_HA_USER=""
    fi
  fi

  _PARMS_FIELDS=()
  mapfile -t _PARMS_FIELDS < <(read_ha_update_from_parms \
    "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" \
    "${USER_PARMS_FILE}" \
    "${ADDON_REPO_DIR}/parms.ini" \
    "${PARMS_FILE}") || true

  PARMS_SOURCE="${_PARMS_FIELDS[0]:-}"
  PARMS_WIN_USER="${_PARMS_FIELDS[1]:-}"
  PARMS_WIN_HOST="${_PARMS_FIELDS[2]:-}"
  PARMS_HA_USER="${_PARMS_FIELDS[3]:-}"
  PARMS_HA_HOST="${_PARMS_FIELDS[4]:-}"
  PARMS_HA_SSH_PORT="${_PARMS_FIELDS[5]:-}"
  PARMS_PW="${_PARMS_FIELDS[6]:-}"
  PARMS_ADDON_SLUG="${_PARMS_FIELDS[7]:-}"
  PARMS_API_TOKEN="${_PARMS_FIELDS[8]:-}"
  PARMS_HEALED_NOTES="${_PARMS_FIELDS[9]:-}"

  # Precedence: Caller env > non-redacted script value > parms.ini [ha_update] > legacy sync.env
  if [ -z "${_CALLER_WIN_USER}" ] && [ "${WIN_USER}" = "<REDACTED>" ]; then
    if [ -n "${PARMS_WIN_USER}" ]; then
      WIN_USER="${PARMS_WIN_USER}"
    elif [ -n "${SAVED_WIN_USER}" ] && [ "${SAVED_WIN_USER}" != "<REDACTED>" ]; then
      WIN_USER="${SAVED_WIN_USER}"
    fi
  fi
  if [ -z "${_CALLER_WIN_HOST}" ] && [ "${WIN_HOST}" = "<REDACTED>" ]; then
    if [ -n "${PARMS_WIN_HOST}" ]; then
      WIN_HOST="${PARMS_WIN_HOST}"
    elif [ -n "${SAVED_WIN_HOST}" ] && [ "${SAVED_WIN_HOST}" != "<REDACTED>" ]; then
      WIN_HOST="${SAVED_WIN_HOST}"
    fi
  fi
  if [ -z "${_CALLER_HA_USER}" ] && [ "${HA_USER}" = "root" ]; then
    if [ -n "${PARMS_HA_USER}" ]; then
      HA_USER="${PARMS_HA_USER}"
    elif [ -n "${SAVED_HA_USER}" ]; then
      HA_USER="${SAVED_HA_USER}"
    fi
  fi
  if [ -z "${_CALLER_HA_HOST}" ] && [ "${HA_HOST}" = "homeassistant.local" ]; then
    if [ -n "${PARMS_HA_HOST}" ]; then
      HA_HOST="${PARMS_HA_HOST}"
    elif [ -n "${SAVED_HA_HOST}" ]; then
      HA_HOST="${SAVED_HA_HOST}"
    fi
  fi
  if [ -z "${_CALLER_HA_SSH_PORT}" ] && [ "${HA_SSH_PORT}" = "22" ]; then
    if [ -n "${PARMS_HA_SSH_PORT}" ]; then
      HA_SSH_PORT="${PARMS_HA_SSH_PORT}"
    elif [ -n "${SAVED_HA_SSH_PORT}" ]; then
      HA_SSH_PORT="${SAVED_HA_SSH_PORT}"
    fi
  fi
  if [ -z "${HA_USER_PASSWORD}" ] && [ -n "${PARMS_PW}" ]; then
    HA_USER_PASSWORD="${PARMS_PW}"
  fi
  if [ -z "${HA_ADDON_SLUG}" ] && [ -n "${PARMS_ADDON_SLUG}" ]; then
    HA_ADDON_SLUG="${PARMS_ADDON_SLUG}"
  fi
  if [ -z "${HA_API_TOKEN}" ] && [ -n "${PARMS_API_TOKEN}" ]; then
    HA_API_TOKEN="${PARMS_API_TOKEN}"
  fi

  # Interactive setup if WIN_USER / WIN_HOST are still unset — saves directly to ~/.config/soil_monitor/parms.ini
  PROMPTED_CREDS=0
  if { [ "${WIN_USER}" = "<REDACTED>" ] || [ "${WIN_HOST}" = "<REDACTED>" ] || [ -z "${WIN_USER}" ] || [ -z "${WIN_HOST}" ]; } && [ -t 0 ]; then
    PROMPTED_CREDS=1
    echo "First-time setup — credentials will be stored under [ha_update] in ${USER_PARMS_FILE} (never overwritten):"
    if [ "${WIN_USER}" = "<REDACTED>" ] || [ -z "${WIN_USER}" ]; then
      read -r -p "  win_user (Windows username for scp, e.g. billt): " _PROMPT_WIN_USER
      [ -n "${_PROMPT_WIN_USER}" ] && WIN_USER="${_PROMPT_WIN_USER}"
    fi
    if [ "${WIN_HOST}" = "<REDACTED>" ] || [ -z "${WIN_HOST}" ]; then
      read -r -p "  win_host (Windows LAN IP, e.g. 192.168.0.224): " _PROMPT_WIN_HOST
      [ -n "${_PROMPT_WIN_HOST}" ] && WIN_HOST="${_PROMPT_WIN_HOST}"
    fi
    read -r -p "  ha_user [${HA_USER}]: " _PROMPT_HA_USER
    [ -n "${_PROMPT_HA_USER}" ] && HA_USER="${_PROMPT_HA_USER}"
    read -r -p "  ha_host [${HA_HOST}]: " _PROMPT_HA_HOST
    [ -n "${_PROMPT_HA_HOST}" ] && HA_HOST="${_PROMPT_HA_HOST}"
    read -r -p "  ha_ssh_port [${HA_SSH_PORT}]: " _PROMPT_HA_SSH_PORT
    [ -n "${_PROMPT_HA_SSH_PORT}" ] && HA_SSH_PORT="${_PROMPT_HA_SSH_PORT}"
    if [ -z "${HA_USER_PASSWORD}" ]; then
      read -r -s -p "  ha_user_password (for sudo -S / sshpass, Enter to skip): " _PROMPT_HA_PW
      echo ""
      [ -n "${_PROMPT_HA_PW}" ] && HA_USER_PASSWORD="${_PROMPT_HA_PW}"
    fi
  fi

  if [ "${WIN_USER}" = "<REDACTED>" ] || [ "${WIN_HOST}" = "<REDACTED>" ] || [ -z "${WIN_USER}" ] || [ -z "${WIN_HOST}" ]; then
    echo "FAILED: Set win_user and win_host under [ha_update] in ${USER_PARMS_FILE} or ${ADDON_REPO_DIR}/parms.ini (or re-run interactively)." >&2
    exit 1
  fi

  # Ensure top-level ./parms.ini and build outputs are git-excluded cleanly via .git/info/exclude
  if [ -d "${ADDON_REPO_DIR}/.git/info" ]; then
    for _excl in "parms.ini" "dist/" ".build_venv_soil_monitor/"; do
      if ! grep -qxF "${_excl}" "${ADDON_REPO_DIR}/.git/info/exclude" 2>/dev/null; then
        printf '\n%s\n' "${_excl}" >> "${ADDON_REPO_DIR}/.git/info/exclude"
      fi
    done
  fi

  # Persist creds into ~/.config/soil_monitor/parms.ini and ./parms.ini when prompted, supplied via env over blank parms, edited in soil_monitor/lib/parms.ini, or missing
  if [ "${PROMPTED_CREDS}" -eq 1 ] || [ -z "${PARMS_WIN_USER}" ] || [ -z "${PARMS_WIN_HOST}" ] || [ "${PARMS_SOURCE}" = "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" ] || [ ! -f "${USER_PARMS_FILE}" ]; then
    save_ha_update_to_parms \
      "${USER_PARMS_FILE}" \
      "${WIN_USER}" \
      "${WIN_HOST}" \
      "${HA_USER}" \
      "${HA_HOST}" \
      "${HA_SSH_PORT}" \
      "${HA_USER_PASSWORD}" \
      "${HA_ADDON_SLUG}" \
      "${HA_API_TOKEN}"
    if [ "${PARMS_SOURCE}" = "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" ] || [ ! -f "${ADDON_REPO_DIR}/parms.ini" ]; then
      cp -f "${USER_PARMS_FILE}" "${ADDON_REPO_DIR}/parms.ini"
      chmod 600 "${ADDON_REPO_DIR}/parms.ini"
    fi
    PARMS_SOURCE="${USER_PARMS_FILE}"
  elif [ ! -f "${ADDON_REPO_DIR}/parms.ini" ] && [ -f "${USER_PARMS_FILE}" ]; then
    cp -f "${USER_PARMS_FILE}" "${ADDON_REPO_DIR}/parms.ini"
    chmod 600 "${ADDON_REPO_DIR}/parms.ini"
  elif [ -f "${USER_PARMS_FILE}" ] && [ -f "${ADDON_REPO_DIR}/parms.ini" ]; then
    if [ "${ADDON_REPO_DIR}/parms.ini" -nt "${USER_PARMS_FILE}" ]; then
      cp -f "${ADDON_REPO_DIR}/parms.ini" "${USER_PARMS_FILE}"
      chmod 600 "${USER_PARMS_FILE}"
    elif [ "${USER_PARMS_FILE}" -nt "${ADDON_REPO_DIR}/parms.ini" ]; then
      cp -f "${USER_PARMS_FILE}" "${ADDON_REPO_DIR}/parms.ini"
      chmod 600 "${ADDON_REPO_DIR}/parms.ini"
    fi
  fi

  WIN_COOKIE_PATH="C:/Users/${WIN_USER}/Downloads/ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app_cookies.txt"

  mkdir -p "${LOCAL_CACHE}" "$(dirname "${COOKIE_FILE}")"
  echo "Sensor Monitor sync script (sh/getlatest.sh v${SCRIPT_VERSION})"
  if [ -n "${PARMS_HEALED_NOTES}" ]; then
    echo "  Auto-healed prior v0.1.55 field shift: ${PARMS_HEALED_NOTES}"
  fi
  _CFG_LINE="  Config (${PARMS_SOURCE:-env/script}): WIN=${WIN_USER}@${WIN_HOST}, HA=${HA_USER}@${HA_HOST}:${HA_SSH_PORT}"
  if [ -n "${HA_ADDON_SLUG}" ]; then
    _CFG_LINE+=", SLUG=${HA_ADDON_SLUG}"
  fi
  echo "${_CFG_LINE}"
  if [ -n "${HA_USER_PASSWORD}" ] && [ -n "${PARMS_SOURCE}" ]; then
    echo "  Loaded [ha_update] ha_user_password from: ${PARMS_SOURCE}"
  fi

  echo "[1/${TOTAL_STEPS}] Fetching cookies from Windows (${WIN_USER}@${WIN_HOST})..."
  if ! scp -o ConnectTimeout=5 "${WIN_USER}@${WIN_HOST}:${WIN_COOKIE_PATH}" "${COOKIE_FILE}"; then
    echo "FAILED: scp could not reach ${WIN_HOST}." >&2
    exit 1
  fi
  chmod 600 "${COOKIE_FILE}"

  # Returns:
  #   0  = downloaded (HTTP 200/206 written atomically via .part)
  #   44 = permanent HTTP 404/410 (Not Found — skip retries immediately)
  #   22 = auth failure HTTP 401/403 (cookie expired/denied — skip retries)
  #   1  = exhausted retries after transient HTTP/network failures
  fetch_with_retry() {
    local url="$1"
    local out_file="$2"
    local max_attempts=4
    local attempt=1
    local tmp_file="${out_file}.part.$$"

    while [ "${attempt}" -le "${max_attempts}" ]; do
      local curl_rc=0
      local http_code="000"
      rm -f "${tmp_file}"

      http_code="$(curl -sSL --http1.1 --connect-timeout 10 --max-time 30 \
        -b "${COOKIE_FILE}" -w '%{http_code}' -o "${tmp_file}" "${url}")" || curl_rc=$?

      if [ "${curl_rc}" -eq 0 ] && { [ "${http_code}" = "200" ] || [ "${http_code}" = "206" ]; }; then
        mv -f "${tmp_file}" "${out_file}"
        return 0
      fi

      rm -f "${tmp_file}"

      # Fail fast on permanent client/auth/not-found statuses
      if [ "${curl_rc}" -eq 0 ] && { [ "${http_code}" = "404" ] || [ "${http_code}" = "410" ]; }; then
        echo "  HTTP ${http_code} Not Found: ${url##*/}" >&2
        return 44
      fi
      if [ "${curl_rc}" -eq 0 ] && { [ "${http_code}" = "401" ] || [ "${http_code}" = "403" ]; }; then
        echo "  HTTP ${http_code} Unauthorized/Forbidden (cookie expired?): ${url##*/}" >&2
        return 22
      fi

      # Determine whether error is retryable (curl network/TLS errors or HTTP 408/429/5xx)
      local reason=""
      if [ "${curl_rc}" -ne 0 ]; then
        reason="curl exit ${curl_rc}"
      elif [ "${http_code}" = "408" ] || [ "${http_code}" = "429" ] || [ "${http_code#5}" != "${http_code}" ]; then
        reason="HTTP ${http_code}"
      else
        echo "  Non-retryable HTTP ${http_code} for ${url##*/}" >&2
        return 1
      fi

      if [ "${attempt}" -lt "${max_attempts}" ]; then
        local delay=$(( (1 << (attempt - 1)) * 2 ))
        echo "  Retry ${attempt}/${max_attempts} for ${url##*/} (${reason}) in ${delay}s..." >&2
        sleep "${delay}"
      else
        echo "  Failed after ${max_attempts} attempts for ${url##*/} (${reason})." >&2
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

  echo "[3/${TOTAL_STEPS}] Checking changed files in release_files.txt..."
  SYNC_STATE_FILE="${LOCAL_CACHE}/.synced_version"
  PREV_SYNC_VER=""
  if [ -f "${SYNC_STATE_FILE}" ]; then
    PREV_SYNC_VER="$(tr -d '[:space:]' < "${SYNC_STATE_FILE}")"
  fi

  MANIFEST_PLAN="$(python3 - "${LOCAL_CACHE}/release_files.txt" "${LOCAL_CACHE}" "${PREV_SYNC_VER}" "${FORCE_FULL}" <<'PYEOF'
import pathlib, re, sys

manifest_path = pathlib.Path(sys.argv[1])
cache_root = pathlib.Path(sys.argv[2])
prev_ver = sys.argv[3].strip().lstrip("v")
force_full = sys.argv[4] == "1"

sections: list[tuple[str, list[str]]] = []
cur_ver = ""
cur_files: list[str] = []
all_unique: list[str] = []
seen_all: set[str] = set()

REMOVED_FILES = {
    "ha_addon/soil_monitor/build.yaml",
    "ha_addon/soil_monitor/ui/package.json",
    "ha_addon/soil_monitor/ui/package-lock.json",
    "ha_addon/soil_monitor/ui/vite.config.ts",
    "ha_addon/soil_monitor/ui/tsconfig.json",
    "ha_addon/soil_monitor/ui/src/index.css",
    "ha_addon/soil_monitor/ui/src/main.tsx",
    "ha_addon/soil_monitor/ui/src/App.tsx",
    "src/data/mergedDocumentation.ts",
}

retired_cache = cache_root / ".retired_files"
if retired_cache.is_file():
    for rline in retired_cache.read_text(encoding="utf-8", errors="replace").splitlines():
        rst = rline.strip()
        if rst:
            REMOVED_FILES.add(rst)

for raw in manifest_path.read_text(encoding="utf-8", errors="replace").splitlines():
    line = raw.strip()
    if not line:
        continue
    m = re.match(r'^\[v([^\]]+)\]', line)
    if m:
        if cur_ver or cur_files:
            sections.append((cur_ver, cur_files))
        cur_ver = m.group(1).strip()
        cur_files = []
        continue
    if line in REMOVED_FILES:
        continue
    cur_files.append(line)
    if line not in seen_all:
        seen_all.add(line)
        all_unique.append(line)

if cur_ver or cur_files:
    sections.append((cur_ver, cur_files))

top_ver = sections[0][0] if sections else ""
top_files = set(sections[0][1]) if sections else set()
section_versions = [v for v, _ in sections if v]
cache_complete = bool(all_unique) and all((cache_root / rel).is_file() for rel in all_unique)

mode = "full"
files_to_fetch = list(all_unique)

if not force_full and prev_ver and prev_ver in section_versions and cache_complete:
    inc_files: list[str] = []
    seen_inc: set[str] = set()
    for ver, flist in sections:
        if ver == prev_ver:
            break
        for rel in flist:
            if rel not in seen_inc:
                seen_inc.add(rel)
                inc_files.append(rel)
    mode = "incremental"
    files_to_fetch = inc_files

print(f"META|{mode}|{top_ver}|{prev_ver}|{len(files_to_fetch)}|{len(all_unique)}")
for rel in files_to_fetch:
    in_latest = "1" if rel in top_files else "0"
    print(f"FILE\t{rel}\t{in_latest}")
PYEOF
)"

  META_LINE="$(printf '%s\n' "${MANIFEST_PLAN}" | head -n 1)"
  IFS='|' read -r _META_TAG SYNC_MODE TOP_MANIFEST_VER PREV_MANIFEST_VER FETCH_COUNT TOTAL_UNIQUE_COUNT <<< "${META_LINE}"
  mapfile -t FILE_ROWS < <(printf '%s\n' "${MANIFEST_PLAN}" | awk -F'\t' '$1 == "FILE" { print $2 "\t" $3 }')

  if [ "${SYNC_MODE}" = "incremental" ]; then
    if [ "${FETCH_COUNT}" -eq 0 ]; then
      echo "  Cache already up to date at v${TOP_MANIFEST_VER} (0/${TOTAL_UNIQUE_COUNT} files to download; pass --full to force)."
    else
      echo "  Incremental sync (${PREV_MANIFEST_VER} -> v${TOP_MANIFEST_VER}): downloading ${FETCH_COUNT} changed file(s) out of ${TOTAL_UNIQUE_COUNT} (pass --full for all)..."
    fi
  else
    echo "  Full sync (v${TOP_MANIFEST_VER}): downloading all ${FETCH_COUNT} unique file(s) listed in release_files.txt..."
  fi

  if [ "${#FILE_ROWS[@]}" -gt 0 ]; then
    for row in "${FILE_ROWS[@]}"; do
      IFS=$'\t' read -r rel_path is_latest_file <<< "${row}"
      dest="${LOCAL_CACHE}/${rel_path}"
      mkdir -p "$(dirname "${dest}")"
      fetch_rc=0
      fetch_with_retry "${APP_URL}/raw/${rel_path}" "${dest}" || fetch_rc=$?
      if [ "${fetch_rc}" -eq 0 ]; then
        echo "  Downloaded: ${dest}"
      elif [ "${fetch_rc}" -eq 44 ] && [ "${is_latest_file}" != "1" ]; then
        echo "  Notice: Skipping retired historical file removed in newer release (HTTP 404): ${rel_path}" >&2
        rm -f "${dest}"
        grep -qxF "${rel_path}" "${LOCAL_CACHE}/.retired_files" 2>/dev/null || printf '%s\n' "${rel_path}" >> "${LOCAL_CACHE}/.retired_files"
      elif [ "${fetch_rc}" -eq 22 ]; then
        echo "FAILED: Authentication error (HTTP 401/403) downloading ${rel_path}. Refresh browser cookies and retry." >&2
        exit 1
      elif [ "${fetch_rc}" -eq 44 ]; then
        echo "FAILED: Required file in latest release v${TOP_MANIFEST_VER} returned HTTP 404: ${rel_path}" >&2
        exit 1
      else
        echo "FAILED: Could not download ${rel_path} after 4 attempts (exit ${fetch_rc})" >&2
        exit 1
      fi
    done
  fi

  if [ -n "${TOP_MANIFEST_VER}" ]; then
    printf '%s\n' "${TOP_MANIFEST_VER}" > "${SYNC_STATE_FILE}"
  fi

  echo "[4/${TOTAL_STEPS}] Building & running latest install_soil_monitor_addon.sh..."
  INSTALLER="${LOCAL_CACHE}/install_soil_monitor_addon.sh"
  python3 - "${LOCAL_CACHE}/ha_addon/soil_monitor" "${INSTALLER}" <<'PYEOF'
import pathlib, shutil, sys

src_root = pathlib.Path(sys.argv[1])
# Clean any retired React/Vite/TS UI build artifacts from persistent local cache
for obsolete in (
    src_root / "build.yaml",
    src_root / "ui" / "package.json",
    src_root / "ui" / "package-lock.json",
    src_root / "ui" / "vite.config.ts",
    src_root / "ui" / "tsconfig.json",
):
    if obsolete.is_file():
        obsolete.unlink()
legacy_ui_src = src_root / "ui" / "src"
if legacy_ui_src.is_dir():
    shutil.rmtree(legacy_ui_src, ignore_errors=True)

out_sh = pathlib.Path(sys.argv[2])
lines = [
    "#!/usr/bin/env bash",
    "set -euo pipefail",
    "echo 'Refreshing soil_monitor/ HA Add-on files cleanly...'",
    "rm -rf soil_monitor",
    "",
]
for p in sorted(src_root.rglob("*")):
    if p.is_file():
        rel = p.relative_to(src_root.parent).as_posix()
        lines.append(f'mkdir -p "{pathlib.Path(rel).parent.as_posix()}"')
        lines.append(f"cat <<'EOF_SOIL_MONITOR_FILE' > \"{rel}\"")
        lines.append(p.read_text(encoding="utf-8").rstrip("\r\n"))
        lines.append("EOF_SOIL_MONITOR_FILE")
        lines.append("")
lines.append("chmod +x soil_monitor/run.sh")
out_sh.write_text("\n".join(lines) + "\n", encoding="utf-8")
PYEOF

  # Before rm -rf soil_monitor, rescue ANY custom non-template edits from soil_monitor/lib/parms.ini into persistent parms.ini files
  if [ -f "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" ] && [ -f "${LOCAL_CACHE}/ha_addon/soil_monitor/lib/parms.ini" ]; then
    python3 - "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" "${LOCAL_CACHE}/ha_addon/soil_monitor/lib/parms.ini" \
      "${USER_PARMS_FILE}" "${ADDON_REPO_DIR}/parms.ini" <<'PYEOF'
import pathlib, re, sys

cur_lib = pathlib.Path(sys.argv[1])
tpl_lib = pathlib.Path(sys.argv[2])
targets = [pathlib.Path(p).expanduser() for p in sys.argv[3:] if p]

def strip_ini_val(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1]
    m = re.match(r'^([^;#]*?)\s+[;#].*$', s)
    if m:
        s = m.group(1).strip()
    elif s.startswith((";", "#")):
        return ""
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1]
    return s

def parse_kv(text: str) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    sec = ""
    for ln in text.splitlines():
        st = ln.strip()
        if not st or st[0] in (";", "#"):
            continue
        m = re.match(r'^\[([^\]]+)\]', st)
        if m:
            sec = m.group(1).strip().lower()
            continue
        if sec and "=" in ln:
            k, v = ln.split("=", 1)
            kl = k.strip().lower()
            if kl:
                out[(sec, kl)] = strip_ini_val(v)
    return out

cur_kv = parse_kv(cur_lib.read_text(encoding="utf-8-sig", errors="replace"))
tpl_kv = parse_kv(tpl_lib.read_text(encoding="utf-8-sig", errors="replace"))
rescued: dict[tuple[str, str], str] = {
    sk: val for sk, val in cur_kv.items()
    if val and val != "<REDACTED>" and val != tpl_kv.get(sk, "")
}

if rescued:
    tpl_text = tpl_lib.read_text(encoding="utf-8-sig", errors="replace")
    for t in targets:
        if not t.is_file():
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(tpl_text, encoding="utf-8")
        lines = t.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True)
        out_lines: list[str] = []
        sec = ""
        updated_keys: set[tuple[str, str]] = set()
        for ln in lines:
            nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
            body = ln[:-len(nl)] if nl else ln
            sm = re.match(r'^\s*\[([^\]]+)\]', body)
            if sm:
                sec = sm.group(1).strip().lower()
                out_lines.append(ln)
                continue
            if sec and "=" in body and not body.strip().startswith((";", "#")):
                kp, vp = body.split("=", 1)
                kl = kp.strip().lower()
                if (sec, kl) in rescued:
                    cm = re.search(r'(\s+[;#].*)$', vp)
                    comment = cm.group(1) if cm else ""
                    out_lines.append(f"{kp.rstrip()} = {rescued[(sec, kl)]}{comment}{nl or chr(10)}")
                    updated_keys.add((sec, kl))
                    continue
            out_lines.append(ln)
        for (r_sec, r_k), r_val in rescued.items():
            if (r_sec, r_k) not in updated_keys:
                inserted = False
                for idx, ln in enumerate(out_lines):
                    sm = re.match(r'^\s*\[([^\]]+)\]', ln.strip())
                    if sm and sm.group(1).strip().lower() == r_sec:
                        out_lines.insert(idx + 1, f"{r_k} = {r_val}\n")
                        inserted = True
                        break
                if not inserted:
                    if out_lines and not out_lines[-1].endswith("\n"):
                        out_lines[-1] += "\n"
                    out_lines.append(f"\n[{r_sec}]\n{r_k} = {r_val}\n")
        tmp = t.with_name(f".{t.name}.tmp")
        tmp.write_text("".join(out_lines), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(t)
    print(f"  Rescued {len(rescued)} custom edit(s) from soil_monitor/lib/parms.ini -> {targets[0]} & {targets[1]} (before resetting Git template).")
PYEOF
  fi

  chmod +x "${INSTALLER}"
  cd "${ADDON_REPO_DIR}" || exit 1
  bash "${INSTALLER}"

  if [ -f "${LOCAL_CACHE}/sh/getlatest.sh" ]; then
    mkdir -p "${ADDON_REPO_DIR}/sh"
    TMP_GETLATEST="${ADDON_REPO_DIR}/sh/.getlatest.sh.tmp.$$"
    cp "${LOCAL_CACHE}/sh/getlatest.sh" "${TMP_GETLATEST}"
    chmod +x "${TMP_GETLATEST}"
    mv -f "${TMP_GETLATEST}" "${ADDON_REPO_DIR}/sh/getlatest.sh"
    echo "  Updated: ${ADDON_REPO_DIR}/sh/getlatest.sh (reads [ha_update] from parms.ini)"
  fi
  if [ -f "${LOCAL_CACHE}/sh/build_and_package.sh" ]; then
    mkdir -p "${ADDON_REPO_DIR}/sh"
    TMP_BUILDPKG="${ADDON_REPO_DIR}/sh/.build_and_package.sh.tmp.$$"
    cp "${LOCAL_CACHE}/sh/build_and_package.sh" "${TMP_BUILDPKG}"
    chmod +x "${TMP_BUILDPKG}"
    mv -f "${TMP_BUILDPKG}" "${ADDON_REPO_DIR}/sh/build_and_package.sh"
    echo "  Updated: ${ADDON_REPO_DIR}/sh/build_and_package.sh (Podman container builder)"
  fi

  if [ -f "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" ]; then
    python3 - "${ADDON_REPO_DIR}/soil_monitor/lib/parms.ini" "${ADDON_REPO_DIR}/soil_monitor" \
      "${USER_PARMS_FILE}" "${ADDON_REPO_DIR}/parms.ini" "${PARMS_FILE}" <<'PYEOF'
import pathlib, sys

tpl_path = pathlib.Path(sys.argv[1]).resolve()
addon_dir = pathlib.Path(sys.argv[2]).resolve()

def parse_template_sections(tpl_text: str):
    sections = []
    cur_l = ""
    cur_hdr = ""
    cur_items = []
    for line in tpl_text.splitlines(keepends=True):
        st = line.strip()
        if st.startswith("[") and "]" in st:
            if cur_l:
                sections.append((cur_l, cur_hdr, cur_items))
            cur_l = st[1 : st.index("]")].strip().lower()
            cur_hdr = line if line.endswith("\n") else line + "\n"
            cur_items = []
            continue
        if cur_l and "=" in line and st and st[0] not in (";", "#"):
            k = line.split("=", 1)[0].strip().lower()
            if k:
                raw_ln = line if line.endswith("\n") else line + "\n"
                cur_items.append((k, raw_ln))
    if cur_l:
        sections.append((cur_l, cur_hdr, cur_items))
    return sections

def merge_parms(cur_text: str, tpl_text: str) -> tuple[str, int, int]:
    tpl_sections = parse_template_sections(tpl_text)
    if not tpl_sections:
        return cur_text, 0, 0
    existing_keys: dict[str, set[str]] = {}
    cur_sec = ""
    lines = cur_text.splitlines(keepends=True)
    for line in lines:
        st = line.strip()
        if st.startswith("[") and "]" in st:
            cur_sec = st[1 : st.index("]")].strip().lower()
            existing_keys.setdefault(cur_sec, set())
            continue
        if cur_sec and "=" in line and st and st[0] not in (";", "#"):
            k = line.split("=", 1)[0].strip().lower()
            if k:
                existing_keys[cur_sec].add(k)
    tpl_by_sec = {sec_l: items for sec_l, _hdr, items in tpl_sections}
    out_lines: list[str] = []
    cur_sec = ""
    added_keys = 0
    added_secs = 0

    def flush_missing(sec_l: str) -> None:
        nonlocal added_keys
        if not sec_l or sec_l not in tpl_by_sec:
            return
        have = existing_keys.get(sec_l, set())
        missing = [raw_ln for k_l, raw_ln in tpl_by_sec[sec_l] if k_l not in have]
        if missing:
            trailing_blanks = []
            while out_lines and not out_lines[-1].strip():
                trailing_blanks.append(out_lines.pop())
            if out_lines and not out_lines[-1].endswith("\n"):
                out_lines[-1] += "\n"
            out_lines.extend(missing)
            existing_keys.setdefault(sec_l, set()).update(
                k_l for k_l, _ln in tpl_by_sec[sec_l]
            )
            while trailing_blanks:
                out_lines.append(trailing_blanks.pop())
            added_keys += len(missing)

    for line in lines:
        st = line.strip()
        if st.startswith("[") and "]" in st:
            flush_missing(cur_sec)
            cur_sec = st[1 : st.index("]")].strip().lower()
        out_lines.append(line)
    flush_missing(cur_sec)

    for sec_l, hdr_ln, items in tpl_sections:
        if sec_l not in existing_keys:
            if out_lines and not out_lines[-1].endswith("\n"):
                out_lines[-1] += "\n"
            if out_lines and out_lines[-1].strip():
                out_lines.append("\n")
            out_lines.append(hdr_ln)
            for _k_l, raw_ln in items:
                out_lines.append(raw_ln)
            added_secs += 1
            added_keys += len(items)

    return ("".join(out_lines) if (added_keys or added_secs) else cur_text), added_secs, added_keys

tpl_text = tpl_path.read_text(encoding="utf-8-sig", errors="replace")
seen: set[pathlib.Path] = set()
for raw_target in sys.argv[3:]:
    if not raw_target:
        continue
    target = pathlib.Path(raw_target).expanduser()
    if not target.is_file():
        continue
    resolved = target.resolve()
    if resolved in seen or resolved == tpl_path or addon_dir in resolved.parents:
        continue
    seen.add(resolved)
    cur_text = target.read_text(encoding="utf-8-sig", errors="replace")
    merged, added_secs, added_keys = merge_parms(cur_text, tpl_text)
    if merged != cur_text:
        tmp = target.with_name(f".{target.name}.tmp")
        tmp.write_text(merged, encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(target)
        print(f"  Merged {added_secs} new section(s) / {added_keys} new key(s) into {target} (all secrets preserved).")
    else:
        print(f"  Verified {target} (secrets & settings preserved, no new template keys).")
PYEOF
    echo "  Note: soil_monitor/lib/parms.ini stays blank for GitHub push; edit your local ${ADDON_REPO_DIR}/parms.ini or ${USER_PARMS_FILE}."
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
    git commit -m "Sensor Monitor ${TAG}"
    git pull --rebase --autostash origin main
    git push origin main
  fi

  if ! git rev-parse -q --verify "refs/tags/${TAG}" >/dev/null; then
    git tag -a "${TAG}" -m "Sensor Monitor ${TAG}"
  fi
  git push origin "${TAG}"

  if [ "${HA_UPDATE}" -ne 1 ]; then
    echo "Done! Pushed and tagged ${TAG}. (Pass --haupdate to also back up and update Home Assistant.)"
    exit 0
  fi

  USE_SSHPASS=0
  if ! command -v ha >/dev/null 2>&1 && [ -n "${HA_USER_PASSWORD}" ]; then
    if ! ssh -p "${HA_SSH_PORT}" -o BatchMode=yes -o ConnectTimeout=5 "${HA_USER}@${HA_HOST}" true >/dev/null 2>&1; then
      if command -v sshpass >/dev/null 2>&1; then
        USE_SSHPASS=1
      else
        echo "  Note: SSH key auth did not succeed and 'sshpass' is not installed; ssh may prompt once while ha_user_password is still passed for remote sudo."
      fi
    fi
  fi

  run_remote_ha_sh() {
    local snippet="$1"
    if command -v ha >/dev/null 2>&1; then
      if [ -n "${HA_API_TOKEN:-}" ] && [ -z "${SUPERVISOR_TOKEN:-}" ]; then
        SUPERVISOR_TOKEN="${HA_API_TOKEN}" sh -c "${snippet}"
      else
        sh -c "${snippet}"
      fi
      return $?
    fi
    local tok_esc=""
    if [ -n "${HA_API_TOKEN:-}" ]; then
      tok_esc=${HA_API_TOKEN//\'/\'\\\'\'}
    fi
    local remote_sh=""
    remote_sh+='IFS= read -r _HA_PW || _HA_PW=""; '
    if [ -n "${tok_esc}" ]; then
      remote_sh+="export SUPERVISOR_TOKEN='${tok_esc}'; "
    fi
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ]; then '
    remote_sh+='for f in /etc/profile.d/*.sh /etc/environment; do [ -r "$f" ] && . "$f" >/dev/null 2>&1 || true; done; '
    remote_sh+='for f in /run/s6/container_environment/SUPERVISOR_TOKEN /etc/s6/container_environment/SUPERVISOR_TOKEN; do '
    remote_sh+='if [ -r "$f" ]; then export SUPERVISOR_TOKEN="$(cat "$f")"; break; fi; done; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ] && command -v sudo >/dev/null 2>&1; then '
    remote_sh+='for f in /run/s6/container_environment/SUPERVISOR_TOKEN /etc/s6/container_environment/SUPERVISOR_TOKEN; do '
    remote_sh+='if tok="$(sudo -n cat "$f" 2>/dev/null)" && [ -n "$tok" ]; then export SUPERVISOR_TOKEN="$tok"; break; fi; done; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ] && [ -n "$_HA_PW" ]; then '
    remote_sh+='for f in /run/s6/container_environment/SUPERVISOR_TOKEN /etc/s6/container_environment/SUPERVISOR_TOKEN; do '
    remote_sh+='if tok="$(printf "%s\n" "$_HA_PW" | sudo -S -p "" cat "$f" 2>/dev/null)" && [ -n "$tok" ]; then export SUPERVISOR_TOKEN="$tok"; break; fi; done; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ]; then '
    remote_sh+='tok="$(printf "%s\n" "$_HA_PW" | sudo -S -p "" sh -c '\''for p in /etc/profile.d/*.sh /etc/environment; do [ -r "$p" ] && . "$p" >/dev/null 2>&1 || true; done; printf "%s" "${SUPERVISOR_TOKEN:-}"'\'' 2>/dev/null)" || true; '
    remote_sh+='[ -n "$tok" ] && export SUPERVISOR_TOKEN="$tok"; fi; '
    remote_sh+='fi; fi; '
    remote_sh+='if [ -z "${SUPERVISOR_TOKEN:-}" ] && [ -r /etc/profile ] && ! grep -qE "exec[[:space:]]+sudo" /etc/profile; then '
    remote_sh+='. /etc/profile >/dev/null 2>&1 || true; fi; '
    remote_sh+='fi; '
    remote_sh+="${snippet} </dev/null"
    local wrapped=${remote_sh//\'/\'\\\'\'}
    if [ "${USE_SSHPASS}" -eq 1 ] && [ -n "${HA_USER_PASSWORD}" ]; then
      printf '%s\n' "${HA_USER_PASSWORD}" | SSHPASS="${HA_USER_PASSWORD}" sshpass -e \
        ssh -p "${HA_SSH_PORT}" -o ConnectTimeout=8 "${HA_USER}@${HA_HOST}" "sh -c '${wrapped}'"
    else
      printf '%s\n' "${HA_USER_PASSWORD:-}" | \
        ssh -p "${HA_SSH_PORT}" -o ConnectTimeout=8 "${HA_USER}@${HA_HOST}" "sh -c '${wrapped}'"
    fi
  }

  run_ha() {
    local ha_cmd="ha"
    local arg escaped
    for arg in "$@"; do
      escaped=${arg//\'/\'\\\'\'}
      ha_cmd+=" '${escaped}'"
    done
    run_remote_ha_sh "${ha_cmd}"
  }

  reload_ha_store() {
    local snippet=""
    snippet+='if command -v curl >/dev/null 2>&1 && [ -n "${SUPERVISOR_TOKEN:-}" ]; then '
    snippet+='  out="$(curl -sS --max-time 240 -w "\nHTTP:%{http_code}" -X POST -H "Authorization: Bearer ${SUPERVISOR_TOKEN}" http://supervisor/store/reload 2>&1)" && rc=0 || rc=$?; '
    snippet+='  code="$(printf "%s\n" "$out" | sed -nE "s/^HTTP:([0-9]+)$/\1/p" | tail -n 1)"; '
    snippet+='  if [ "$rc" -eq 0 ] && [ "$code" = "200" ]; then exit 0; fi; '
    snippet+='  if printf "%s" "$out" | grep -qiE "Could not resolve host|Failed to connect"; then '
    snippet+='    ha store reload; exit $?; '
    snippet+='  fi; '
    snippet+='  printf "%s\n" "$out"; exit "${rc:-1}"; '
    snippet+='else '
    snippet+='  ha store reload; '
    snippet+='fi'
    run_remote_ha_sh "${snippet}"
  }

  lookup_soil_addon() {
    local raw_json="$1"
    python3 - "${HA_ADDON_SLUG}" "${raw_json}" <<'PYEOF'
import json, sys

requested_slug = (sys.argv[1] or "").strip()
raw_text = (sys.argv[2] or "").strip()

payload = None
decoder = json.JSONDecoder()
for start_ch in ("{", "["):
    idx = raw_text.find(start_ch)
    if idx != -1:
        try:
            payload, _ = decoder.raw_decode(raw_text, idx)
            break
        except Exception:
            pass

if payload is None:
    snippet = raw_text[:200].replace("\n", " ")
    print(f"DEBUG: Unexpected non-JSON from ha apps/addons list: {snippet!r}", file=sys.stderr)
    sys.exit(2)

data = payload.get("data", payload) if isinstance(payload, dict) else payload
addons = None
if isinstance(data, dict):
    for key in ("apps", "addons"):
        if isinstance(data.get(key), list):
            addons = data[key]
            break
elif isinstance(data, list):
    addons = data

if not isinstance(addons, list):
    print(f"DEBUG: Unexpected JSON keys in ha apps/addons list: {list(data.keys()) if isinstance(data, dict) else type(data).__name__}", file=sys.stderr)
    sys.exit(2)

def is_installed(item: dict) -> bool:
    val = item.get("installed", True)
    if isinstance(val, bool):
        return val
    return str(val).strip().lower() not in ("false", "0", "no")

def is_auto_match(item: dict) -> bool:
    slug = str(item.get("slug") or "").strip()
    name = str(item.get("name") or "").strip().lower()
    url = str(item.get("url") or "").strip().lower()
    return (
        slug.endswith("_soil_monitor")
        or slug in ("soil_monitor", "local_soil_monitor")
        or "soil_monitor" in slug.lower()
        or "sensor monitor" in name
        or "yard soil monitor" in name
        or "billt408/home-assistant-addons" in url
    )

def is_suffix_match(item: dict) -> bool:
    if not requested_slug:
        return False
    slug = str(item.get("slug") or "").strip()
    return slug == requested_slug or slug.endswith(f"_{requested_slug}") or requested_slug.endswith(f"_{slug}")

installed_items = [item for item in addons if isinstance(item, dict) and is_installed(item)]
candidates = []
used_fallback = False

if requested_slug:
    candidates = [item for item in installed_items if str(item.get("slug") or "").strip() == requested_slug]
    if not candidates:
        candidates = [item for item in installed_items if is_suffix_match(item)]
    if not candidates:
        candidates = [item for item in installed_items if is_auto_match(item)]
        if candidates:
            used_fallback = True
else:
    candidates = [item for item in installed_items if is_auto_match(item)]

candidates.sort(key=lambda x: (str(x.get("slug", "")) == "local_soil_monitor", str(x.get("slug", ""))))

if not candidates:
    store_hits = [
        item.get("slug") for item in addons
        if isinstance(item, dict) and not is_installed(item) and (is_suffix_match(item) or is_auto_match(item))
    ]
    installed_desc = ", ".join(
        f"{item.get('slug')} ({item.get('name', '?')})"
        for item in addons[:25]
        if isinstance(item, dict)
    ) or "<none>"
    if requested_slug:
        print(f"  Requested ha_addon_slug: {requested_slug!r}", file=sys.stderr)
    print(f"  Installed HA apps/add-ons seen: {installed_desc}", file=sys.stderr)
    if store_hits:
        print(f"  Found uninstalled store match: {store_hits[0]} — install it first in HA UI or via: ha apps install {store_hits[0]}", file=sys.stderr)
    sys.exit(1)

match = candidates[0]
if used_fallback:
    print(
        f"  Note: ha_addon_slug={requested_slug!r} did not match any installed add-on; using auto-discovered {match.get('slug')}.",
        file=sys.stderr,
    )
print(str(match.get("slug", "")).replace("\r", "").replace("\n", " "))
print(str(match.get("version", "")).replace("\r", "").replace("\n", " "))
print(str(match.get("version_latest", "")).replace("\r", "").replace("\n", " "))
print("true" if match.get("update_available") else "false")
PYEOF
  }

  echo "[6/6] Checking Home Assistant for updates, backing up, and updating (${HA_USER}@${HA_HOST})..."
  HA_APPS_CMD="addons"
  HA_BACKUP_FLAG="--addons"
  if run_ha apps --help >/dev/null 2>&1; then
    HA_APPS_CMD="apps"
    HA_BACKUP_FLAG="--app"
  fi

  ADDON_SLUG=""
  CUR_VERSION=""
  LATEST_VERSION=""
  UPDATE_AVAILABLE="false"

  for attempt in 1 2 3 4; do
    echo "  (${attempt}/4) Reloading HA store (Supervisor reload, up to 240s)..."
    RELOAD_OUT=""
    if ! RELOAD_OUT="$(reload_ha_store 2>&1)"; then
      echo "  Note: store reload attempt ${attempt}/4 returned early (${RELOAD_OUT:-timeout}); checking apps list in 5s..." >&2
      sleep 5
    fi

    if ! ADDONS_JSON="$(run_ha "${HA_APPS_CMD}" list --raw-json)"; then
      if [ "${attempt}" -lt 4 ]; then
        echo "  Waiting 5s before retrying app list query..." >&2
        sleep 5
        continue
      fi
      echo "FAILED: Could not query installed apps via 'ha ${HA_APPS_CMD} list --raw-json' on ${HA_USER}@${HA_HOST}:${HA_SSH_PORT}." >&2
      echo "  Verify the Home Assistant SSH add-on is running, auth/password works, and SUPERVISOR_TOKEN is accessible." >&2
      exit 1
    fi

    if INFO_OUTPUT="$(lookup_soil_addon "${ADDONS_JSON}")"; then
      _INFO_FIELDS=()
      mapfile -t _INFO_FIELDS <<< "${INFO_OUTPUT}"
      ADDON_SLUG="${_INFO_FIELDS[0]:-}"
      CUR_VERSION="${_INFO_FIELDS[1]:-}"
      LATEST_VERSION="${_INFO_FIELDS[2]:-}"
      UPDATE_AVAILABLE="${_INFO_FIELDS[3]:-false}"
    else
      echo "FAILED: Sensor Monitor is not installed on ${HA_HOST} (set ha_addon_slug in [ha_update] if customized, or install the add-on in HA Settings -> Apps/Add-ons)." >&2
      exit 1
    fi

    if [ "${CUR_VERSION}" = "${VERSION}" ] && [ "${UPDATE_AVAILABLE}" != "true" ]; then
      echo "  Soil Monitor (${ADDON_SLUG}) is already on v${VERSION}."
      echo "Done! Pushed and verified ${TAG}."
      exit 0
    fi

    if [ "${UPDATE_AVAILABLE}" = "true" ] && { [ "${LATEST_VERSION}" = "${VERSION}" ] || [ "${attempt}" -eq 4 ]; }; then
      break
    fi

    if [ "${attempt}" -lt 4 ]; then
      echo "  Waiting 5s for GitHub store metadata to reflect ${VERSION} (saw latest=${LATEST_VERSION})..."
      sleep 5
    fi
  done

  if [ "${UPDATE_AVAILABLE}" != "true" ]; then
    echo "WARNING: HA Supervisor shows no update for ${ADDON_SLUG} (installed=${CUR_VERSION}, latest=${LATEST_VERSION}, pushed=${VERSION})." >&2
    exit 1
  fi

  BACKUP_NAME="soil_monitor_pre_${TAG}_$(date +%Y%m%d_%H%M%S)"
  echo "  Creating backup first: ${BACKUP_NAME} (${HA_BACKUP_FLAG} ${ADDON_SLUG})..."
  if ! run_ha backups new --name "${BACKUP_NAME}" "${HA_BACKUP_FLAG}" "${ADDON_SLUG}"; then
    echo "FAILED: Backup failed - aborting update before modifying ${ADDON_SLUG}." >&2
    exit 1
  fi

  echo "  Updating ${ADDON_SLUG} (${CUR_VERSION} -> ${LATEST_VERSION})..."
  UPDATE_OUT=""
  if ! UPDATE_OUT="$(run_ha "${HA_APPS_CMD}" update "${ADDON_SLUG}" 2>&1)"; then
    printf '%s\n' "${UPDATE_OUT}" >&2
    if printf '%s' "${UPDATE_OUT}" | grep -qiE "context deadline exceeded|Client\.Timeout|timed out|deadline"; then
      echo "  Notice: HA CLI timed out waiting on Supervisor while building ${ADDON_SLUG}; polling up to 5m for completion..."
      UPDATE_DONE=0
      for poll_i in $(seq 1 30); do
        sleep 10
        if POLL_JSON="$(run_ha "${HA_APPS_CMD}" list --raw-json 2>/dev/null)" && POLL_INFO="$(lookup_soil_addon "${POLL_JSON}" 2>/dev/null)"; then
          _POLL_FIELDS=()
          mapfile -t _POLL_FIELDS <<< "${POLL_INFO}"
          P_CUR="${_POLL_FIELDS[1]:-}"
          P_AVAIL="${_POLL_FIELDS[3]:-false}"
          echo "    [${poll_i}/30] ${ADDON_SLUG}: installed=${P_CUR}, update_available=${P_AVAIL}"
          if [ "${P_CUR}" = "${LATEST_VERSION}" ] && [ "${P_AVAIL}" != "true" ]; then
            UPDATE_DONE=1
            break
          fi
        fi
      done
      if [ "${UPDATE_DONE}" -ne 1 ]; then
        echo "FAILED: Timed out waiting for '${ADDON_SLUG}' to reach ${LATEST_VERSION}." >&2
        exit 1
      fi
    else
      echo "FAILED: 'ha ${HA_APPS_CMD} update ${ADDON_SLUG}' failed." >&2
      exit 1
    fi
  else
    [ -n "${UPDATE_OUT}" ] && printf '%s\n' "${UPDATE_OUT}"
  fi

  echo "Done! Pushed ${TAG}, backed up ${ADDON_SLUG} (${BACKUP_NAME}), and updated to ${LATEST_VERSION}."
)
}

_soilnode_getlatest_main "$@"
