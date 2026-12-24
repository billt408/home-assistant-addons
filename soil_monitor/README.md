# Sensor Monitor — Documentation Table of Contents

> Generic Home Assistant Add-on & standalone container documentation.
> All credentials, IP addresses, Wi-Fi SSIDs, usernames, and node names are redacted with `<PLACEHOLDER>` tokens.

## Table of Contents

1. **Architecture & Machine Roles** — Pi 4B HA Add-on workers (`MQTT_INGESTOR`, `STORAGE_WORKER`, `ANALYTICS_POOL`, `STALE_WATCHDOG`, `PARMS_WATCHER`, `SMS_ALERTER`, `ESPHOME_FLASHER`), SSRF-safe Web/SSE proxy, `App Log`, `ESP32 System Log`, and cancelable **Wake-Wait** dialog
2. **MQTT Discovery, Topics & Device Control** — `<topic_prefix>/<node_id>/moisture`, `/battery`, `/signal`, `/debug`, `/status`, `/read_now`, `/restart`, `/deep_sleep`, `/sleep_now`, `/rssi_request`, and `no_sensor` noise filtering
3. **Dry-Soil & Low-Battery SMS Alerts (`[sms_alerts]`)** — Twilio, SMTP Email-to-SMS, Webhook, independent `cooldown_hours` / `battery_cooldown_hours` & hysteresis, shared `send_window`, and Alert Log pruning
4. **Configuration Reference (`/data/parms.ini`)** — Template merging, `<REDACTED>` secret masking, and add-on option precedence
5. **ESPHome Compiler & USB / OTA Flasher** — Local (`Pi 4B`) vs Remote (`NUC SSH/SFTP`) compilation, presets, and `secrets.yaml`
6. **Bash Scripts & Standalone Containers** — Complete guide for `sh/getlatest.sh`, `sh/build_and_package.sh`, and `ha_addon/soil_monitor/run.sh`
7. **`moisture2` Assembly, Sealing & UI Flashing** — Step-by-step build instructions: heat-set inserts, soldering, XT30U potting, zip-tie & O-ring cord placement, battery placement, lid sealing, Module 1 ↔ Module 2 connection, and UI config/flashing

See `DOCS.md` for full details and the **Network Topology (Pan & Zoom)** tab for an interactive diagram of the NUC, Pi 4B, optional NAS, and ESP32 node fleet.
