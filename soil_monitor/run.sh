#!/usr/bin/with-contenv bashio

bashio::log.info "Starting Yard Soil Monitor Home Assistant Add-on"

PORT=$(bashio::config 'port')
[ -z "${PORT}" ] && PORT=7124

export PORT
export SOIL_DATA_DIR="/data"
export SOIL_PARMS_PATH="/data/parms.ini"
export SOIL_DB_PATH="/data/soil_monitor.db"
export SOIL_MQTT_HOST=$(bashio::config 'mqtt_host')
export SOIL_MQTT_PORT=$(bashio::config 'mqtt_port')
export SOIL_MQTT_USER=$(bashio::config 'mqtt_username')
export SOIL_MQTT_PASSWORD=$(bashio::config 'mqtt_password')
export SOIL_MQTT_TOPIC_PREFIX=$(bashio::config 'mqtt_topic_prefix')
export SOIL_TIMEZONE=$(bashio::config 'timezone')
export SOIL_RETENTION_DAYS=$(bashio::config 'retention_days')

mkdir -p /data
cd /app

# Support graceful dashboard-triggered restarts (exit code 75)
while true; do
  bashio::log.info "Launching Yard Soil Monitor on port ${PORT} (MQTT ${SOIL_MQTT_HOST}:${SOIL_MQTT_PORT}, prefix ${SOIL_MQTT_TOPIC_PREFIX})"
  python3 main.py --port "${PORT}"
  EXIT_CODE=$?
  if [ "${EXIT_CODE}" -eq 75 ]; then
    bashio::log.warning "Graceful restart requested (exit 75). Relaunching in 1s..."
    sleep 1
    continue
  fi
  exit "${EXIT_CODE}"
done
