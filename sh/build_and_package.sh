#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Sensor Monitor — Standalone Podman Build & Package Script (RHEL 9.8 / Win)
# Usage: bash sh/build_and_package.sh [rhel|windows|both]   (default: both)
# ==============================================================================
TARGET="${1:-both}"
if [[ "${TARGET}" != "rhel" && "${TARGET}" != "windows" && "${TARGET}" != "both" ]]; then
    echo "Usage: $0 [rhel|windows|both]" >&2
    exit 1
fi

# ==============================================================================
# Configuration (auto-detects home-assistant-addons or SoilNode Studio layout)
# ==============================================================================
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -f "${PROJECT_ROOT}/soil_monitor/main.py" ]]; then
    SRC_DIR="${PROJECT_ROOT}/soil_monitor"
elif [[ -f "${PROJECT_ROOT}/ha_addon/soil_monitor/main.py" ]]; then
    SRC_DIR="${PROJECT_ROOT}/ha_addon/soil_monitor"
else
    echo "ERROR: Could not locate soil_monitor/main.py under ${PROJECT_ROOT}" >&2
    exit 1
fi

ENTRY_SCRIPT="${SRC_DIR}/main.py"
REQ_FILE="${SRC_DIR}/requirements.txt"
CONFIG_YAML="${SRC_DIR}/config.yaml"
UI_DIR="${SRC_DIR}/ui"

IMAGE_NAME="yard-soil-monitor"
IMAGE_TAG="$(sed -nE "s/^version:[[:space:]]*[\"']?([^\"'# ]+).*/\1/p" "${CONFIG_YAML}" | head -n 1 || true)"
IMAGE_TAG="${IMAGE_TAG:-0.1.124}"

BUILD_VENV="${PROJECT_ROOT}/.build_venv_soil_monitor"
DIST_DIR="${PROJECT_ROOT}/dist/soil_monitor"
CTX_DIR="${DIST_DIR}/ctx"
WIN_PKG_DIR="${DIST_DIR}/windows_package"
WIN_ARCHIVE="${WIN_PKG_DIR}/${IMAGE_NAME}-${IMAGE_TAG}-windows-amd64.tar"
CONTAINER_PORT="${CONTAINER_PORT:-7124}"

# ==============================================================================
# 1. Pre-flight Checks
# ==============================================================================
echo "==> [1/7] Running pre-flight checks (Target: ${TARGET}, Version: ${IMAGE_TAG})..."
for req_path in \
    "${ENTRY_SCRIPT}" \
    "${REQ_FILE}" \
    "${SRC_DIR}/lib/parms.ini" \
    "${SRC_DIR}/lib/soilmonitor/__init__.py" \
    "${SRC_DIR}/lib/soilmonitor/config.py" \
    "${SRC_DIR}/lib/soilmonitor/storage.py" \
    "${SRC_DIR}/lib/soilmonitor/analytics.py" \
    "${SRC_DIR}/lib/soilmonitor/coordinator.py" \
    "${SRC_DIR}/lib/soilmonitor/mqtt_ingestor.py" \
    "${SRC_DIR}/lib/soilmonitor/parms_watcher.py" \
    "${SRC_DIR}/lib/soilmonitor/sms_alerter.py" \
    "${SRC_DIR}/lib/soilmonitor/web_server.py" \
    "${SRC_DIR}/lib/soilmonitor/esphome_flasher.py" \
    "${UI_DIR}/index.html" \
    "${UI_DIR}/styles.css" \
    "${UI_DIR}/charts.js" \
    "${UI_DIR}/modals.js" \
    "${UI_DIR}/app.js"
do
    if [[ ! -f "${req_path}" ]]; then
        echo "ERROR: Required file not found: ${req_path}" >&2
        exit 1
    fi
done

if ! command -v podman >/dev/null 2>&1; then
    echo "ERROR: podman is not installed. Run: sudo dnf install -y podman" >&2
    exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 is required for pre-build verification." >&2
    exit 1
fi

# ==============================================================================
# 2. Set Up Isolated Build Virtual Environment & Verify Dependencies
# ==============================================================================
echo "==> [2/7] Preparing isolated verification virtual environment..."
if [[ ! -d "${BUILD_VENV}" ]]; then
    python3 -m venv "${BUILD_VENV}"
fi

# shellcheck disable=SC1091
source "${BUILD_VENV}/bin/activate"

python -m pip install --upgrade pip wheel setuptools >/dev/null
echo "    Installing runtime dependencies from ${REQ_FILE}..."
python -m pip install -r "${REQ_FILE}" >/dev/null

# ==============================================================================
# 3. Verify All Runtime & Local Imports + First-Startup DB Auto-Init
# ==============================================================================
echo "==> [3/7] Verifying all imports and first-startup auto-initialization..."
TMP_SMOKE_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_SMOKE_DIR}"' EXIT

PYTHONPATH="${SRC_DIR}" SOIL_DATA_DIR="${TMP_SMOKE_DIR}" SOIL_PARMS_PATH="${TMP_SMOKE_DIR}/parms.ini" SOIL_DB_PATH="${TMP_SMOKE_DIR}/soil_monitor.db" python -c "
import pathlib
import aiohttp
import aiomqtt
import paramiko
import serial
import yaml
import lib.soilmonitor.config as cfg
import lib.soilmonitor.storage as storage_mod
import lib.soilmonitor.analytics as analytics_mod
import lib.soilmonitor.coordinator as coordinator_mod
import lib.soilmonitor.mqtt_ingestor as mqtt_mod
import lib.soilmonitor.parms_watcher as parms_mod
import lib.soilmonitor.sms_alerter as sms_mod
import lib.soilmonitor.web_server as web_mod
import lib.soilmonitor.esphome_flasher as flash_mod
import main as entry_mod

assert callable(entry_mod.run_engine), 'main.run_engine missing'
assert callable(entry_mod.request_graceful_restart), 'main.request_graceful_restart missing'
assert callable(cfg.load_settings), 'config.load_settings missing'
assert callable(analytics_mod.compute_sensor_analytics_batch), 'compute_sensor_analytics_batch missing'
assert hasattr(coordinator_mod, 'SoilCoordinator'), 'SoilCoordinator missing'
assert hasattr(mqtt_mod, 'MqttIngestorWorker'), 'MqttIngestorWorker missing'
assert hasattr(parms_mod, 'ParmsWatcher'), 'ParmsWatcher missing'
assert hasattr(sms_mod, 'SmsAlerterWorker'), 'SmsAlerterWorker missing'
assert hasattr(web_mod, 'SoilWebServer'), 'SoilWebServer missing'
assert hasattr(flash_mod, 'EspHomeFlasherManager'), 'EspHomeFlasherManager missing'

# Confirm plain UI assets exist directly under ui/ and parms.ini + SQLite WAL database build cleanly on first startup
ui_dir = pathlib.Path(cfg.APP_ROOT) / 'ui'
for asset_name in ('index.html', 'styles.css', 'charts.js', 'modals.js', 'app.js'):
    assert (ui_dir / asset_name).is_file(), f'Plain UI asset missing: {ui_dir / asset_name}'
parms_path = cfg.load_settings()
assert parms_path.is_file(), f'First-startup parms.ini was not created at {parms_path}'
st = storage_mod.SoilStorage(cfg.DB_PATH)
assert pathlib.Path(cfg.DB_PATH).is_file(), f'First-startup SQLite DB was not created at {cfg.DB_PATH}'
rows = st.list_sensors()
assert isinstance(rows, list), 'list_sensors() did not return a list'
st.close()
print(f'    Verified Sensor Monitor v{cfg.APP_VERSION}: imports, plain UI assets, and auto-created parms.ini & SQLite WAL DB OK.')
"
rm -rf "${TMP_SMOKE_DIR}"
trap - EXIT

# ==============================================================================
# 4. Stage Standalone Container Build Context
# ==============================================================================
echo "==> [4/7] Staging clean container build context in ${CTX_DIR}..."
rm -rf "${DIST_DIR}"
mkdir -p "${CTX_DIR}/ui" "${CTX_DIR}/lib"

cp "${ENTRY_SCRIPT}" "${CTX_DIR}/main.py"
cp "${REQ_FILE}" "${CTX_DIR}/requirements.txt"
cp "${SRC_DIR}/DOCS.md" "${CTX_DIR}/DOCS.md"
cp "${SRC_DIR}/README.md" "${CTX_DIR}/README.md"
cp -R "${SRC_DIR}/lib/." "${CTX_DIR}/lib/"

for ui_asset in index.html styles.css charts.js modals.js app.js; do
    cp "${UI_DIR}/${ui_asset}" "${CTX_DIR}/ui/"
done

# Remove any host __pycache__ / build artifacts from staged context
find "${CTX_DIR}" -name "__pycache__" -type d -prune -exec rm -rf {} +

# Standalone entrypoint wrapper (no HA bashio required; handles exit code 75 graceful restarts)
cat <<'EOF' > "${CTX_DIR}/entrypoint.sh"
#!/usr/bin/env bash
set -uo pipefail

DATA_DIR="${SOIL_DATA_DIR:-/data}"
export SOIL_DATA_DIR="${DATA_DIR}"
export SOIL_PARMS_PATH="${SOIL_PARMS_PATH:-${DATA_DIR}/parms.ini}"
export SOIL_DB_PATH="${SOIL_DB_PATH:-${DATA_DIR}/soil_monitor.db}"

mkdir -p "${DATA_DIR}"
cd /home/soilmonitor/app

while true; do
    /opt/venv/bin/python main.py "$@"
    EXIT_CODE=$?
    if [[ "${EXIT_CODE}" -eq 75 ]]; then
        echo "Graceful restart requested (exit 75). Relaunching in 1s..."
        sleep 1
        continue
    fi
    exit "${EXIT_CODE}"
done
EOF
chmod 0755 "${CTX_DIR}/entrypoint.sh"

if [[ -f "${PROJECT_ROOT}/parms.ini" ]]; then
    cp "${PROJECT_ROOT}/parms.ini" "${DIST_DIR}/parms.ini"
elif [[ -f "${SRC_DIR}/lib/parms.ini" ]]; then
    cp "${SRC_DIR}/lib/parms.ini" "${DIST_DIR}/parms.ini"
fi

# ==============================================================================
# 5. Generate Containerfile Pinned to RHEL 9.8 (UBI 9.8, Zero Node/npm)
# ==============================================================================
echo "==> [5/7] Generating Containerfile (RHEL 9.8 UBI Minimal + Python 3.12)..."
cat <<'EOF' > "${DIST_DIR}/Containerfile"
# Red Hat Universal Base Image 9.8 (RHEL 9.8) with Python 3.12 (no Node/npm required)
FROM registry.access.redhat.com/ubi9/ubi-minimal:9.8

RUN microdnf install -y --setopt=install_weak_deps=0 \
      python3.12 python3.12-pip shadow-utils ca-certificates tzdata \
      git tar gzip unzip findutils && \
    microdnf clean all

# Non-root group & user 'soilmonitor' (UID 1001 / GID 1001)
RUN groupadd --gid 1001 soilmonitor && \
    useradd --uid 1001 --gid 1001 --create-home --home-dir /home/soilmonitor --shell /bin/bash soilmonitor

WORKDIR /home/soilmonitor/app
RUN mkdir -p /home/soilmonitor/app /data /data/esphome /data/.platformio && \
    chown -R soilmonitor:soilmonitor /home/soilmonitor /data

COPY --chown=soilmonitor:soilmonitor ctx/requirements.txt ./requirements.txt
RUN python3.12 -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir --upgrade pip wheel setuptools && \
    /opt/venv/bin/pip install --no-cache-dir -r ./requirements.txt && \
    python3.12 -m venv /opt/esphome-venv && \
    /opt/esphome-venv/bin/pip install --no-cache-dir --upgrade pip wheel setuptools && \
    /opt/esphome-venv/bin/pip install --no-cache-dir "esphome>=2024.12.0" && \
    ln -sf /opt/esphome-venv/bin/esphome /usr/local/bin/esphome

COPY --chown=soilmonitor:soilmonitor ctx/main.py ./main.py
COPY --chown=soilmonitor:soilmonitor ctx/DOCS.md ctx/README.md ./
COPY --chown=soilmonitor:soilmonitor ctx/lib ./lib
COPY --chown=soilmonitor:soilmonitor ctx/ui ./ui
COPY --chown=soilmonitor:soilmonitor ctx/entrypoint.sh ./entrypoint.sh
RUN chmod 0755 /home/soilmonitor/app/entrypoint.sh

USER soilmonitor
WORKDIR /home/soilmonitor/app

ENV PYTHONUNBUFFERED=1
ENV PORT=7124
ENV SOIL_DATA_DIR=/data
ENV SOIL_PARMS_PATH=/data/parms.ini
ENV SOIL_DB_PATH=/data/soil_monitor.db
ENV PLATFORMIO_CORE_DIR=/data/.platformio
ENV ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT=1
ENV PATH="/opt/venv/bin:/opt/esphome-venv/bin:${PATH}"

EXPOSE 7124
VOLUME ["/data"]

ENTRYPOINT ["/home/soilmonitor/app/entrypoint.sh"]
CMD ["--port", "7124", "--ini", "/data/parms.ini"]
EOF

# ==============================================================================
# 6. Build Container Image (linux/amd64) & Write RHEL Launcher
# ==============================================================================
echo "==> [6/7] Building Podman container image '${IMAGE_NAME}:${IMAGE_TAG}' (linux/amd64)..."
cd "${DIST_DIR}"
podman build --platform linux/amd64 -t "${IMAGE_NAME}:${IMAGE_TAG}" -t "${IMAGE_NAME}:latest" -f Containerfile "${DIST_DIR}"
podman run --rm --entrypoint /opt/venv/bin/python "${IMAGE_NAME}:${IMAGE_TAG}" -c "import aiohttp, aiomqtt, paramiko, serial, yaml; from lib.soilmonitor.coordinator import SoilCoordinator; print('Container runtime deps OK')"

cat <<EOF > "${DIST_DIR}/run_rhel.sh"
#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="\$(cd "\$(dirname "\${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="\${SOIL_HOST_DATA_DIR:-\${SCRIPT_DIR}/data}"
PORT="\${SOIL_PORT:-${CONTAINER_PORT}}"

mkdir -p "\${DATA_DIR}"
if [[ ! -f "\${DATA_DIR}/parms.ini" && -f "\${SCRIPT_DIR}/parms.ini" ]]; then
    cp "\${SCRIPT_DIR}/parms.ini" "\${DATA_DIR}/parms.ini"
    chmod 600 "\${DATA_DIR}/parms.ini"
fi
podman unshare chown -R 1001:1001 "\${DATA_DIR}" >/dev/null 2>&1 || true

podman rm -f "${IMAGE_NAME}" >/dev/null 2>&1 || true

USB_DEVICE_FLAGS=()
for tty_dev in /dev/ttyACM* /dev/ttyUSB*; do
    if [[ -e "\${tty_dev}" ]]; then
        USB_DEVICE_FLAGS+=(--device "\${tty_dev}:\${tty_dev}")
    fi
done

# First startup automatically builds /data/soil_monitor.db (SQLite WAL) and merges /data/parms.ini
podman run -d \\
  --name "${IMAGE_NAME}" \\
  --restart unless-stopped \\
  "\${USB_DEVICE_FLAGS[@]}" \\
  -p "\${PORT}:7124" \\
  -v "\${DATA_DIR}:/data:Z" \\
  "${IMAGE_NAME}:${IMAGE_TAG}" \\
  --port 7124 --ini /data/parms.ini

echo "Started ${IMAGE_NAME} on http://localhost:\${PORT}"
podman ps --filter "name=${IMAGE_NAME}"
EOF
chmod 0755 "${DIST_DIR}/run_rhel.sh"

# ==============================================================================
# 7. Package Windows Container Archive (if target is 'windows' or 'both')
# ==============================================================================
if [[ "${TARGET}" == "windows" || "${TARGET}" == "both" ]]; then
    echo "==> [7/7] Packaging container archive for Windows..."
    mkdir -p "${WIN_PKG_DIR}/data"

    podman save --format docker-archive -o "${WIN_ARCHIVE}" "${IMAGE_NAME}:${IMAGE_TAG}"

    if [[ -f "${DIST_DIR}/parms.ini" ]]; then
        cp "${DIST_DIR}/parms.ini" "${WIN_PKG_DIR}/parms.ini"
    fi

    cat <<EOF > "${WIN_PKG_DIR}/run_windows.bat"
@echo off
setlocal
cd /d "%~dp0"

set "CTR_BIN="
where podman >nul 2>&1 && set "CTR_BIN=podman"
if not defined CTR_BIN (
    where docker >nul 2>&1 && set "CTR_BIN=docker"
)
if not defined CTR_BIN (
    echo ERROR: Neither podman nor docker was found in PATH.
    pause
    exit /b 1
)

if not exist "data" mkdir data
if not exist "data\\parms.ini" (
    if exist "parms.ini" (
        copy "parms.ini" "data\\parms.ini" >nul
        echo Seeded data\\parms.ini from package template ^(edit [mqtt] / [sms_alerts] as needed^).
    )
)

echo [1/3] Loading image ${IMAGE_NAME}:${IMAGE_TAG} using %CTR_BIN%...
%CTR_BIN% load -i "${IMAGE_NAME}-${IMAGE_TAG}-windows-amd64.tar"

echo [2/3] Removing any previous container instance...
%CTR_BIN% rm -f ${IMAGE_NAME} >nul 2>&1

echo [3/3] Starting ${IMAGE_NAME} container on port ${CONTAINER_PORT}...
%CTR_BIN% run -d ^
  --name ${IMAGE_NAME} ^
  --restart unless-stopped ^
  -p ${CONTAINER_PORT}:7124 ^
  -v "%cd%\\data:/data" ^
  ${IMAGE_NAME}:${IMAGE_TAG} ^
  --port 7124 --ini /data/parms.ini

echo.
echo Container started! Dashboard available at http://localhost:${CONTAINER_PORT}
echo First startup automatically initializes data\\soil_monitor.db and data\\parms.ini.
%CTR_BIN% ps --filter "name=${IMAGE_NAME}"
pause
EOF
    sed -i 's/$/\r/' "${WIN_PKG_DIR}/run_windows.bat"
else
    echo "==> [7/7] Skipping Windows archive export (TARGET=${TARGET})."
fi

echo ""
echo "=============================================================================="
echo "BUILD & PACKAGING COMPLETE (Target: ${TARGET})"
echo "  Podman Image      : ${IMAGE_NAME}:${IMAGE_TAG} & ${IMAGE_NAME}:latest"
if [[ "${TARGET}" == "rhel" || "${TARGET}" == "both" ]]; then
    echo "  RHEL Launcher     : ${DIST_DIR}/run_rhel.sh"
fi
if [[ "${TARGET}" == "windows" || "${TARGET}" == "both" ]]; then
    echo "  Windows Bundle    : ${WIN_PKG_DIR}/"
    echo "    - Image Archive : ${WIN_ARCHIVE}"
    echo "    - Launcher      : ${WIN_PKG_DIR}/run_windows.bat"
fi
echo "  Container User    : soilmonitor (UID 1001 / GID 1001)"
echo "  Data Volume       : /data (auto-creates parms.ini + SQLite WAL db on 1st boot)"
echo "  Exposed Port      : ${CONTAINER_PORT} -> 7124"
echo "=============================================================================="
