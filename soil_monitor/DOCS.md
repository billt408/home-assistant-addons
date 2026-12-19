# Yard Soil Monitor (Home Assistant Add-on)

Multi-sensor soil moisture collector, SQLite WAL time-series engine, and React + TypeScript + Tailwind dashboard designed for Home Assistant OS on Raspberry Pi 4B.

## Architecture

- **Frontend (`ui/`)**: React + TypeScript + Vite + Tailwind CSS compiled during Docker Stage 1 into `/app/ui/dist` with relative paths (`base: './'`) so it loads seamlessly under both **Home Assistant Ingress** and direct `http://homeassistant.local:7124`.
- **Parallel Async Backend (`main.py` + `lib/soilmonitor/`)**:
  - `MQTT_INGESTOR`: Async `aiomqtt` listener subscribing to `tumi/+/moisture` JSON payloads (`{ device_id, chip, voltage, unit, level, source, rssi_dbm, ts }`).
  - `STORAGE_WORKER`: Batched SQLite WAL writer storing readings and sensor metadata in `/data/soil_monitor.db`.
  - `ANALYTICS_POOL`: `ProcessPoolExecutor` computing linear drying slopes (`%/hr`) and irrigation jump events off the asyncio event loop.
  - `STALE_WATCHDOG`: Flags nodes silent longer than `sleep_minutes * stale_multiplier + grace`.
  - `PARMS_WATCHER`: Monitors `/data/parms.ini` SHA-256 checksums and supports secret-preserving `<REDACTED>` live edits.
