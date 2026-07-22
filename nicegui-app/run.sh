#!/usr/bin/with-contenv bashio

bashio::log.info "Starting NiceGUI Home Assistant app"

# Read configuration option for port from HA config
PORT=$(bashio::config 'port')

if [ -z "$PORT" ]; then
  PORT=8124
fi

bashio::log.info "Running NiceGUI on port ${PORT}"

cd /app
exec python3 main.py --port "${PORT}"
