#!/usr/bin/env bash
(
  set -uo pipefail
  trap 'echo "ERROR on line $LINENO (command: $BASH_COMMAND)" >&2' ERR

  WIN_USER="${WIN_USER:-billt}"
  WIN_HOST="${WIN_HOST:-192.168.0.224}"
  WIN_COOKIE_PATH="C:/Users/${WIN_USER}/Downloads/ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app_cookies.txt"

  APP_URL="https://ais-dev-2tg55vpwsdrxwx5mfbfhr3-385810160664.us-east1.run.app"
  LOCAL_CACHE="${HOME}/.cache/soilnode_studio"
  COOKIE_FILE="${HOME}/.cache/soilnode_cookies.txt"
  ADDON_REPO_DIR="$(pwd)"

  mkdir -p "${LOCAL_CACHE}" "$(dirname "${COOKIE_FILE}")"

  echo "[1/5] Fetching cookies from Windows (${WIN_USER}@${WIN_HOST})..."
  if ! scp -o ConnectTimeout=5 "${WIN_USER}@${WIN_HOST}:${WIN_COOKIE_PATH}" "${COOKIE_FILE}"; then
    echo "FAILED: scp could not reach ${WIN_HOST}." >&2
    exit 1
  fi
  chmod 600 "${COOKIE_FILE}"

  echo "[2/5] Downloading release_files.txt..."
  if ! curl -fsSL -b "${COOKIE_FILE}" "${APP_URL}/raw/release_files.txt" -o "${LOCAL_CACHE}/release_files.txt"; then
    echo "FAILED: Could not fetch ${APP_URL}/raw/release_files.txt." >&2
    exit 1
  fi

  if grep -qi "<html" "${LOCAL_CACHE}/release_files.txt"; then
    echo "FAILED: Got HTML login page instead of release_files.txt (cookie expired)." >&2
    exit 1
  fi

  echo "[3/5] Downloading unique files listed in release_files.txt..."
  mapfile -t FILES < <(grep -vE '^\s*$|^\[v' "${LOCAL_CACHE}/release_files.txt" | awk '!seen[$0]++')

  for rel_path in "${FILES[@]}"; do
    [[ "${rel_path}" == "ha_addon/soil_monitor/build.yaml" ]] && continue
    dest="${LOCAL_CACHE}/${rel_path}"
    mkdir -p "$(dirname "${dest}")"
    if ! curl -fsSL -b "${COOKIE_FILE}" "${APP_URL}/raw/${rel_path}" -o "${dest}"; then
      echo "FAILED: Could not download ${rel_path}" >&2
      exit 1
    fi
  done

  echo "[4/5] Building & running latest install_soil_monitor_addon.sh..."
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

  VERSION=$(sed -nE "s/^version:[[:space:]]*[\"']?([^\"'# ]+).*/\1/p" soil_monitor/config.yaml | head -n 1)
  if [ -z "${VERSION}" ]; then
    echo "FAILED: Could not read version from soil_monitor/config.yaml" >&2
    exit 1
  fi
  TAG="v${VERSION}"

  echo "[5/5] Committing, tagging (${TAG}), and pushing soil_monitor/ to GitHub..."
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

  echo "Done! Pushed and tagged ${TAG}."
)