# Yard Soil Monitor (Home Assistant Add-on)

Multi-sensor soil moisture collector, SQLite WAL time-series engine, and zero-dependency plain HTML/CSS/JS dashboard designed for Home Assistant OS and standalone Podman containers.

## Architecture

- **Frontend (`ui/`)**: Pure standalone HTML/CSS/JS (`index.html`, `styles.css`, `charts.js`, `modals.js`, `app.js`) served directly from `/app/ui` with zero `npm`, Node.js, or bundler steps required, using relative paths (`./styles.css`, `./charts.js`, `api/...`) so it loads offline seamlessly under both **Home Assistant Ingress** and direct `http://homeassistant.local:7124`. Renders separate **Soil Moisture** and **Battery Power Remaining (%)** SVG timelines anchored to live wall-clock time across the selected lookback window (`6h`/`24h`/`7d`/`30d`) with interactive **pan and zoom** down to **1-minute granularity** (drag-to-zoom selection, drag-to-pan when zoomed, Shift+drag sub-zoom, cursor-centered mouse-wheel zoom, toolbar zoom/pan buttons, and double-click reset), fetching full-resolution SQLite samples via `/api/history` and `/api/battery-history` `start_ts`/`end_ts` range queries. Uses stable high-contrast colors, distinct stroke dash patterns (`Solid`, `Dashed`, `Dotted`, `Dash-Dot`, `Short Dash`, etc.), latest-point markers, matching legend line swatches, 5-level Wi-Fi RSSI signal-bar shadowbox badges, and all configuration/SMS/Alert Log modals.
- **Parallel Async Backend (`main.py` + `lib/soilmonitor/`)**:
  - `MQTT_INGESTOR`: Async `aiomqtt` listener subscribing to `tumi/+/moisture` JSON payloads (`{ device_id, chip, voltage, unit, level, source, rssi_dbm, battery_pct, battery_v, ts }`), `tumi/+/battery` JSON payloads (`{ device_id, battery_pct, battery_v, rssi_dbm, ts }`), and `tumi/+/signal` JSON payloads (`{ device_id, chip, rssi_dbm, source, ts }`). Supports on-demand per-sensor Wi-Fi signal checks from the dashboard via `POST /api/sensors/{device_id}/rssi-check` -> MQTT publish to `tumi/<device_id>/rssi_request` and live UI update of signal strength (`dBm`), sent timestamp (`last_rssi_ts`), and a 5-level signal-bar shadowbox badge (`Strong` >= `-50 dBm`, `VGood` `-51..-67`, `Good` `-68..-75`, `Fair` `-76..-84`, `Weak` <= `-85`).
  - `STORAGE_WORKER`: Batched SQLite WAL writer storing soil moisture readings (`readings`), LiPo battery telemetry (`battery_readings`), latest per-sensor Wi-Fi RSSI + sent timestamp (`sensors.last_rssi_dbm`, `sensors.last_rssi_ts`), and sensor metadata in `/data/soil_monitor.db` (supporting up to 900 full-resolution or stride-sampled points per sensor per queried `start_ts`/`end_ts` time window).
  - `ANALYTICS_POOL`: `ProcessPoolExecutor` computing linear drying slopes (`%/hr`) and irrigation jump events off the asyncio event loop.
  - `STALE_WATCHDOG`: Flags nodes silent longer than `sleep_minutes * stale_multiplier + grace`.
  - `PARMS_WATCHER`: Monitors `/data/parms.ini` SHA-256 checksums and supports secret-preserving `<REDACTED>` live edits.
  - `SMS_ALERTER`: Dispatches text alerts to configured phone numbers when a registered active sensor drops into dry territory (`moisture_pct <= dry_alert_pct`), with per-sensor SQLite cooldown and hysteresis tracking.
  - `ESPHOME_FLASHER`: Self-contained `esphome` YAML compiler and USB/OTA firmware flasher (`lib/soilmonitor/esphome_flasher.py`) running on Debian Bookworm (`glibc`) with persistent `/data/esphome/` configs (`<node>.yaml` + masked `secrets.yaml`) and persistent `/data/.platformio` toolchain cache.

## MQTT Authentication & Auto-Discovery

- **Automatic (Recommended):** Leave `mqtt_password` blank in the add-on **Configuration** tab. Via `services: [mqtt:want]`, Home Assistant Supervisor automatically provisions and injects the `core-mosquitto` credentials (`bashio::services mqtt`).
- **Manual Add-on Options:** Enter `mqtt_username` and `mqtt_password` in the **Configuration** tab, click **Save**, then **Restart** the add-on.
- **Live `/data/parms.ini`:** If `mqtt_password` is blank in HA Options, editing `username` / `password` inside the dashboard's **Edit parms.ini** modal takes precedence across graceful restarts (`exit 75`).

## Dry-Soil SMS Text Alerts (`[sms_alerts]`)

- Open **SMS Alerts** (or **Text Alerts**) in the dashboard toolbar to add/remove recipient phone numbers, choose a provider (`twilio`, `email_sms`, or `webhook`), set repeat `cooldown_hours` and recovery `hysteresis_pct`, and click **Save & Send Test to All**.
- **Strict Cooldown Enforcement (`cooldown_hours`, `sms_cooldown_ts`):** Once a dry-soil alert is queued, automatic repeat alerts for that sensor are strictly blocked until `cooldown_hours` elapses (checked atomically inside SQLite on wall-clock time so moisture bounces above `dry_alert_pct + hysteresis_pct` or queued MQTT message bursts never reset or bypass the active cooldown timer).
- For **Email-to-SMS (`email_sms`)**, recipients must be carrier SMS gateway addresses (e.g., `4085551234@vtext.com`, `4085551234@txt.att.net`, `4085551234@tmomail.net`, `4085551234@msg.fi.google.com`) or email addresses. The SMTP client tries your configured port (`587` STARTTLS) and automatically falls back to **IPv4** and **port `465` (`SMTP_SSL`)** if a container IPv6 route or router firewall resets port `587`. Gmail accounts require a 16-character Google App Password.
- Recipient numbers and provider settings persist in the `[sms_alerts]` section of `/data/parms.ini`, with `twilio_auth_token`, `smtp_password`, and `webhook_token` masked as `<REDACTED>`.
- Every text includes: Zone/Location, Sensor Name & ID, local Date/Time, Moisture %, Dry Alert threshold, Raw Voltage & calibration span, State (`DRY`), Chip, and Wi-Fi RSSI.
- **`send_window` (default `09:00-19:00` in `America/Los_Angeles` / PST):** Automatic dry-soil alerts only send during your configured time window. Dry readings outside the window hold cleanly without burning cooldown so the alert fires once the window opens (manual **Send Test** buttons always send immediately).
- **Sent Alert Log & `alert_log_retention_days` (default `90`):** Every dry-soil and manual test alert dispatch attempt (`ok`, `partial`, or `error`) is persisted in the SQLite `alert_logs` table and viewable via **Alert Log** in the dashboard (`GET /api/sms-alerts/logs`). Adjust **Alert Log Retention (days)** in **SMS Alerts** (or `alert_log_retention_days` under `[sms_alerts]` in `/data/parms.ini`) to automatically prune older entries on save and hourly.
- The **Yard Sensor Fleet** table and **SMS Alerts** modal display each sensor's **Last SMS** timestamp, **Cooldown Time Left**, and a per-sensor **Reset** button (`POST /api/sensors/{device_id}/sms-cooldown/reset`) that clears only the active cooldown timer (`sms_cooldown_ts = 0`) and re-arms alerts immediately while preserving `last_dry_sms_ts` alert history.

## Automated Sync, Backup & Update (`sh/getlatest.sh`)

- `sh/getlatest.sh` reads all sync and Home Assistant update credentials directly from `[ha_update]` inside **`~/.config/soil_monitor/parms.ini`** or **`./parms.ini`** (auto-created at the repo root, hidden from git via `.git/info/exclude`, and kept automatically mirrored newest-over-older so editing either local file updates both while leaving `soil_monitor/lib/parms.ini` clean for GitHub). If you accidentally edit `soil_monitor/lib/parms.ini` before updating, `sh/getlatest.sh` automatically rescues any custom non-template edits into both `~/.config/soil_monitor/parms.ini` and `./parms.ini` (`chmod 600`) before resetting `soil_monitor/lib/parms.ini` for GitHub push:
  - `win_user` — Windows SSH/SCP username owning `Downloads\..._cookies.txt`
  - `win_host` — Windows LAN IP or hostname for `scp`
  - `ha_user` — Home Assistant SSH username (default `root`, e.g. `billt`)
  - `ha_host` — Home Assistant hostname or LAN IP for SSH CLI updates (default `homeassistant.local`, e.g. `192.168.0.x`; `sh/getlatest.sh` also accepts `ha_ip_address`/`ha_ip` as aliases, picks the newer-modified of `./parms.ini` vs `~/.config/soil_monitor/parms.ini`, and auto-heals `v0.1.55` tab-shifted `ha_host == ha_user_password` values)
  - `ha_ssh_port` — Home Assistant SSH port (default `22`)
  - `ha_user_password` — Password for `ha_user` used for `sudo -S` token lookup & optional `sshpass` SSH login (masked as `<REDACTED>` in the UI editor)
  - `ha_addon_slug` — Optional explicit HA add-on slug override (blank for auto-discovery by slug, name, or repo URL; short slugs like `soil_monitor` automatically resolve to repo-prefixed `<hash>_soil_monitor` slugs and fall back to auto-discovery if unmatched)
  - `ha_api_token` — Optional Supervisor API token override (blank to auto-load via SSH; masked as `<REDACTED>`)
- Running `bash sh/getlatest.sh` checks `~/.cache/soilnode_studio/.synced_version` so only changed files download (`--full` forces all files), displays every downloaded path, updates `soil_monitor/` and `sh/getlatest.sh`, **non-destructively merges any new sections/keys** from `soil_monitor/lib/parms.ini` into your existing `~/.config/soil_monitor/parms.ini` / `./parms.ini` (`chmod 600`, preserving all secrets and values), and pushes `soil_monitor/` + tag to GitHub (`--haupdate` is **off by default**). Inside Home Assistant, `/data/parms.ini` persists across add-on rebuilds and runs the same non-destructive merge automatically on startup via `ensure_parms_file()`.
- Pass `bash sh/getlatest.sh --haupdate` to also connect to Home Assistant via SSH (or call `ha` locally if on `PATH`), load `SUPERVISOR_TOKEN` cleanly, and use `ha apps` (or `ha addons` on legacy Supervisor) to run:
  1. `ha store reload` (with `ha apps list --raw-json` match by slug, `Yard Soil Monitor` name, or repo URL — printing installed add-on slugs or uninstalled store matches if not found) to detect the pushed update.
  2. `ha backups new --name "soil_monitor_pre_<tag>_<timestamp>" --app <slug>` to create a pre-update partial backup first (`--addons` on legacy Supervisor CLI).
  3. `ha apps update <slug>` to upgrade the running Yard Soil Monitor app.

## Standalone Podman Container (`sh/build_and_package.sh`)

- Run `bash sh/build_and_package.sh [rhel|windows|both]` (default: `both`) to verify imports, plain `ui/` assets, and first-startup DB/config initialization, then build a single-stage rootless RHEL 9.8 (`ubi9/ubi-minimal:9.8`, Python 3.12, zero Node/npm, non-root `soilmonitor` UID/GID `1001`) Podman image (`yard-soil-monitor:<version>`) that mounts `/data` read-write and supports exit-code `75` dashboard restarts without requiring `bashio` or Home Assistant Supervisor.
- On 1st startup inside the container, `load_settings()` -> `ensure_parms_file()` and `SoilStorage._init_schema()` automatically seed `/data/parms.ini` and initialize `/data/soil_monitor.db` (SQLite WAL + all tables/indexes).
- Outputs `dist/soil_monitor/run_rhel.sh` for RHEL Podman hosts and `dist/soil_monitor/windows_package/` (`yard-soil-monitor-<version>-windows-amd64.tar` + `run_windows.bat`) for Windows Podman/Docker Desktop.

## Self-Contained ESPHome YAML Compiler & USB / OTA Flasher (`Flash Firmware`)

- Click **Flash Firmware** in the dashboard toolbar to compile and flash brand-new or existing **XIAO ESP32-S3** / **XIAO ESP32-C3** nodes directly inside Yard Soil Monitor (no external ESPHome add-on required):
  1. **Target Method**: Select **USB Serial (Pi 4B)** (`/dev/ttyACM*` or `/dev/ttyUSB*`, exposed via `uart: true` in `config.yaml`, with **Rescan USB**) or **Wi-Fi OTA** (`<node>.local` / IP).
  2. **Device YAML (`<node>.yaml`)**: Pick a built-in preset (`moisture4.yaml`, `c3-moisture4.yaml`, `device1.yaml`), reload a previously saved file from `/data/esphome/`, upload a `.yaml` file, or paste your YAML directly.
  3. **`secrets.yaml` (`/data/esphome/secrets.yaml`, `chmod 600`)**: Upload, paste, or edit your Wi-Fi / MQTT / API / OTA secrets. Secret values are masked as `<REDACTED>` on read and preserved automatically on save. Leaving **Auto-generate missing `*_api_key` / `*_ota_password` & seed MQTT/webserver** checked automatically generates any missing keys referenced by `!secret` tags and seeds MQTT credentials from `[mqtt]` in `/data/parms.ini`.
  4. **Compile & Flash**: Click **Compile Only**, **Upload Only**, or **Build & Flash Device** (`esphome run --no-logs`) and watch live streaming build/esptool progress in the terminal panel. The first compile caches PlatformIO ESP32 toolchains under `/data/.platformio` (~1–3 minutes on Pi 4B); subsequent builds and OTA updates finish much faster.
