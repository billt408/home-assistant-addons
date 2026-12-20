# Yard Soil Monitor (Home Assistant Add-on)

Multi-sensor soil moisture collector, SQLite WAL time-series engine, and React + TypeScript + Tailwind dashboard designed for Home Assistant OS on Raspberry Pi 4B.

## Architecture

- **Frontend (`ui/`)**: React + TypeScript + Vite + Tailwind CSS compiled during Docker Stage 1 into `/app/ui/dist` with relative paths (`base: './'`) so it loads seamlessly under both **Home Assistant Ingress** and direct `http://homeassistant.local:7124`. Renders separate **Soil Moisture** and **Battery Power Remaining (%)** SVG timelines anchored to live wall-clock time across the selected lookback window (`6h`/`24h`/`7d`/`30d`) with interactive **pan and zoom** down to **1-minute granularity** (drag-to-zoom selection, drag-to-pan when zoomed, Shift+drag sub-zoom, cursor-centered mouse-wheel zoom, toolbar zoom/pan buttons, and double-click reset), fetching full-resolution SQLite samples via `/api/history` and `/api/battery-history` `start_ts`/`end_ts` range queries. Uses stable high-contrast colors, distinct stroke dash patterns (`Solid`, `Dashed`, `Dotted`, `Dash-Dot`, `Short Dash`, etc.), latest-point markers, and matching legend line swatches.
- **Parallel Async Backend (`main.py` + `lib/soilmonitor/`)**:
  - `MQTT_INGESTOR`: Async `aiomqtt` listener subscribing to `tumi/+/moisture` JSON payloads (`{ device_id, chip, voltage, unit, level, source, rssi_dbm, battery_pct, battery_v, ts }`) and `tumi/+/battery` JSON payloads (`{ device_id, battery_pct, battery_v, ts }`).
  - `STORAGE_WORKER`: Batched SQLite WAL writer storing soil moisture readings (`readings`), LiPo battery telemetry (`battery_readings`), and sensor metadata in `/data/soil_monitor.db` (supporting up to 900 full-resolution or stride-sampled points per sensor per queried `start_ts`/`end_ts` time window).
  - `ANALYTICS_POOL`: `ProcessPoolExecutor` computing linear drying slopes (`%/hr`) and irrigation jump events off the asyncio event loop.
  - `STALE_WATCHDOG`: Flags nodes silent longer than `sleep_minutes * stale_multiplier + grace`.
  - `PARMS_WATCHER`: Monitors `/data/parms.ini` SHA-256 checksums and supports secret-preserving `<REDACTED>` live edits.
  - `SMS_ALERTER`: Dispatches text alerts to configured phone numbers when a registered active sensor drops into dry territory (`moisture_pct <= dry_alert_pct`), with per-sensor SQLite cooldown and hysteresis tracking.

## MQTT Authentication & Auto-Discovery

- **Automatic (Recommended):** Leave `mqtt_password` blank in the add-on **Configuration** tab. Via `services: [mqtt:want]`, Home Assistant Supervisor automatically provisions and injects the `core-mosquitto` credentials (`bashio::services mqtt`).
- **Manual Add-on Options:** Enter `mqtt_username` and `mqtt_password` in the **Configuration** tab, click **Save**, then **Restart** the add-on.
- **Live `/data/parms.ini`:** If `mqtt_password` is blank in HA Options, editing `username` / `password` inside the dashboard's **Edit parms.ini** modal takes precedence across graceful restarts (`exit 75`).

## Dry-Soil SMS Text Alerts (`[sms_alerts]`)

- Open **SMS Alerts** (or **Text Alerts**) in the dashboard toolbar to add/remove recipient phone numbers, choose a provider (`twilio`, `email_sms`, or `webhook`), set repeat `cooldown_hours` and recovery `hysteresis_pct`, and click **Save & Send Test to All**.
- For **Email-to-SMS (`email_sms`)**, recipients must be carrier SMS gateway addresses (e.g., `4085551234@vtext.com`, `4085551234@txt.att.net`, `4085551234@tmomail.net`, `4085551234@msg.fi.google.com`) or email addresses. The SMTP client tries your configured port (`587` STARTTLS) and automatically falls back to **IPv4** and **port `465` (`SMTP_SSL`)** if a container IPv6 route or router firewall resets port `587`. Gmail accounts require a 16-character Google App Password.
- Recipient numbers and provider settings persist in the `[sms_alerts]` section of `/data/parms.ini`, with `twilio_auth_token`, `smtp_password`, and `webhook_token` masked as `<REDACTED>`.
- Every text includes: Zone/Location, Sensor Name & ID, local Date/Time, Moisture %, Dry Alert threshold, Raw Voltage & calibration span, State (`DRY`), Chip, and Wi-Fi RSSI.
- **`send_window` (default `09:00-19:00` in `America/Los_Angeles` / PST):** Automatic dry-soil alerts only send during your configured time window. Dry readings outside the window hold cleanly without burning cooldown so the alert fires once the window opens (manual **Send Test** buttons always send immediately).
- **Sent Alert Log & `alert_log_retention_days` (default `90`):** Every dry-soil and manual test alert dispatch attempt (`ok`, `partial`, or `error`) is persisted in the SQLite `alert_logs` table and viewable via **Alert Log** in the dashboard (`GET /api/sms-alerts/logs`). Adjust **Alert Log Retention (days)** in **SMS Alerts** (or `alert_log_retention_days` under `[sms_alerts]` in `/data/parms.ini`) to automatically prune older entries on save and hourly.
- The **Yard Sensor Fleet** table and **SMS Alerts** modal display each sensor's **Last SMS** timestamp, **Cooldown Time Left**, and a per-sensor **Reset** button (`POST /api/sensors/{device_id}/sms-cooldown/reset`) to immediately re-arm dry-soil alerts for that node while preserving its last alert history.

## Automated Sync, Backup & Update (`sh/getlatest.sh`)

- Running `bash sh/getlatest.sh` on the RHEL NUC prints the script version, checks `~/.cache/soilnode_studio/.synced_version` so only files changed since the last synced version are downloaded (`--full` forces re-downloading all unique files in `release_files.txt`), displays the full local path of every downloaded file, updates `soil_monitor/` and `sh/getlatest.sh` (preserving `WIN_USER`/`WIN_HOST`/`HA_USER`/`HA_HOST`), and pushes `soil_monitor/` + tag to GitHub (`--haupdate` is **off by default**).
- Pass `bash sh/getlatest.sh --haupdate` to also connect to Home Assistant via SSH (`HA_USER@HA_HOST`, defaulting to `root@homeassistant.local` or set `HA_USER=billt` in the download modal/env, or locally if `ha` is on `PATH`). Set `ha_user_password` under `[ha_update]` in `parms.ini` (`./parms.ini`, `~/.config/soil_monitor/parms.ini`, or `soil_monitor/lib/parms.ini`) for password-backed `sudo -S` token lookup and optional `sshpass` SSH login. The script automatically loads `SUPERVISOR_TOKEN` inside non-interactive SSH sessions and uses `ha apps` (falling back to `ha addons` on older Supervisor releases) to run:
  1. `ha store reload` (with `ha apps list --raw-json` check) to detect the pushed update.
  2. `ha backups new --name "soil_monitor_pre_<tag>_<timestamp>" --app <slug>` to create a pre-update partial backup first (`--addons` on legacy Supervisor CLI).
  3. `ha apps update <slug>` to upgrade the running Yard Soil Monitor app.
