#!/usr/bin/with-contenv bashio

bashio::log.info "Starting Yard Soil Monitor Home Assistant Add-on"

PORT=$(bashio::config 'port')
[ -z "${PORT}" ] || [ "${PORT}" = "null" ] && PORT=7124

export PORT
export SOIL_DATA_DIR="/data"
export SOIL_PARMS_PATH="/data/parms.ini"
export SOIL_DB_PATH="/data/soil_monitor.db"
export PLATFORMIO_CORE_DIR="/data/.platformio"
export ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT="${ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT:-1}"
[ -d "/opt/esphome-venv/bin" ] && export PATH="/opt/esphome-venv/bin:${PATH}"
[ -d "/opt/venv/bin" ] && export PATH="/opt/venv/bin:${PATH}"
export SOIL_MQTT_TOPIC_PREFIX=$(bashio::config 'mqtt_topic_prefix')
export SOIL_TIMEZONE=$(bashio::config 'timezone')
export SOIL_RETENTION_DAYS=$(bashio::config 'retention_days')

mkdir -p /data /data/esphome /data/.platformio
cd /app

# Support graceful dashboard-triggered restarts (exit code 75)
while true; do
  PARMS_HAS_PASS=false
  if [ -f "${SOIL_PARMS_PATH}" ] && grep -Eq '^[[:space:]]*password[[:space:]]*=[[:space:]]*[^[:space:]#;]+' "${SOIL_PARMS_PATH}"; then
    PARMS_HAS_PASS=true
  fi

  if bashio::config.has_value 'mqtt_password'; then
    bashio::log.info "Using MQTT credentials from HA Add-on configuration."
    export SOIL_MQTT_HOST=$(bashio::config 'mqtt_host')
    export SOIL_MQTT_PORT=$(bashio::config 'mqtt_port')
    export SOIL_MQTT_USER=$(bashio::config 'mqtt_username')
    export SOIL_MQTT_PASSWORD=$(bashio::config 'mqtt_password')
  elif [ "${PARMS_HAS_PASS}" = "true" ]; then
    bashio::log.info "Using MQTT credentials from /data/parms.ini."
    unset SOIL_MQTT_HOST SOIL_MQTT_PORT SOIL_MQTT_USER SOIL_MQTT_PASSWORD || true
  elif bashio::services.available "mqtt"; then
    bashio::log.info "Using Home Assistant Supervisor MQTT service discovery."
    export SOIL_MQTT_HOST=$(bashio::services mqtt "host")
    export SOIL_MQTT_PORT=$(bashio::services mqtt "port")
    export SOIL_MQTT_USER=$(bashio::services mqtt "username")
    export SOIL_MQTT_PASSWORD=$(bashio::services mqtt "password")
  else
    bashio::log.info "Using configured MQTT host/user defaults (no password set)."
    bashio::config.has_value 'mqtt_host' && export SOIL_MQTT_HOST=$(bashio::config 'mqtt_host')
    bashio::config.has_value 'mqtt_port' && export SOIL_MQTT_PORT=$(bashio::config 'mqtt_port')
    bashio::config.has_value 'mqtt_username' && export SOIL_MQTT_USER=$(bashio::config 'mqtt_username')
    unset SOIL_MQTT_PASSWORD || true
  fi

  bashio::log.info "Launching Yard Soil Monitor on port ${PORT} (MQTT ${SOIL_MQTT_HOST:-parms.ini}:${SOIL_MQTT_PORT:-1883}, user=${SOIL_MQTT_USER:-parms.ini}, prefix=${SOIL_MQTT_TOPIC_PREFIX})"
  python3 main.py --port "${PORT}"
  EXIT_CODE=$?
  if [ "${EXIT_CODE}" -eq 75 ]; then
    bashio::log.warning "Graceful restart requested (exit 75). Relaunching in 1s..."
    sleep 1
    continue
  fi
  exit "${EXIT_CODE}"
done
