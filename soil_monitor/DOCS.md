# Sensor Monitor — Full Reference Documentation

> Generic, redacted technical reference for the **Sensor Monitor** Home Assistant Add-on, optional **NUC Remote Build Host**, **ESP32 Sensor Fleet**, and supporting **Bash Automation Scripts**.

## Table of Contents

- [1. Architecture & Workers](#1-architecture--workers)
- [2. MQTT Authentication & Payloads](#2-mqtt-authentication--payloads)
- [3. Dry-Soil & Low-Battery SMS Alerts & Cooldowns](#3-dry-soil--low-battery-sms-alerts--cooldowns)
- [4. ESPHome Compiler, Remote SSH Builds & USB/OTA Flashing](#4-esphome-compiler-remote-ssh-builds--usbota-flashing)
- [5. Bash Scripts & Standalone Container Packaging](#5-bash-scripts--standalone-container-packaging)
- [6. `moisture2` Step-by-Step Assembly, Sealing & UI Flashing](#6-moisture2-step-by-step-assembly-sealing--ui-flashing)

---

## 1. Architecture & Workers

- **Frontend (`ui/`):** Zero-build HTML/CSS/JS (`index.html`, `styles.css`, `charts.js`, `modals.js`, `app.js`) served directly from `/app/ui` using relative paths so it loads cleanly under both **Home Assistant Ingress** and direct HTTP (`http://<PI4B_LAN_IP>:7124`). Includes a top-right **`Action ▾`** toolbar dropdown (**Add Sensor**, **Flash Firmware**, **Test Reading**, **SMS Alerts**, **Alert Log**, **App Log**, **parms.ini**, **Docs**, **Refresh**), separate **Soil Moisture**, **Battery Power Remaining (%)**, and **Wi-Fi Signal Strength (dBm)** SVG charts with interactive pan/zoom down to 1-minute granularity and **Timeframe filter** dropdowns (`6h`, `24h`, `7d`, `30d`), plus the **Sensor Fleet** table with a **Location filter** dropdown, search input, `Awake Hold` / `Paused` status badges, per-row grouped **Actions ▾** dropdown (**Open URL (Web UI)**, **System Log (ESP32)**, **Force Reading**, **Check Signal**, **Restart ESP32**, **Keep Awake (Hold)**, **Sleep Now**, **App Log (Node)**, **Capture Calibration Point**, **Pause / Resume Monitoring**, **Reset Alert Cooldowns**, **View / Download YAML**, **Flash Firmware**, **Edit Sensor**, **Delete Sensor**), and per-node **Firmware** badge.
- **`MQTT_INGESTOR` (`mqtt_ingestor.py`):** Async `aiomqtt` listener subscribing to `<topic_prefix>/+/moisture`, `/battery`, `/signal`, `/debug`, and `/status`. Tracks node activity timestamps & cached MQTT debug logs, parses `ip_address`, `node_name`, and `firmware_version`, and dispatches `deep_sleep` (`ON`/`OFF` retained), `sleep_now`, `read_now`, `restart`, and `rssi_request` commands.
- **`STORAGE_WORKER` (`storage.py`):** Batched SQLite WAL writer persisting telemetry in `/data/soil_monitor.db` (`readings`, `battery_readings`, `signal_readings`, `sensors` including `keep_awake` and `active`, `discovered_unregistered`, `alert_logs`). Supports partial sensor calibration (`calibrate_sensor_point`), pause/resume toggles (`set_sensor_active`), and bare/floating pin `no_sensor` noise filtering.
- **`ANALYTICS_POOL` (`analytics.py`):** `ProcessPoolExecutor` computing linear drying slopes (`%/hr`) and irrigation jump events off the asyncio event loop.
- **`STALE_WATCHDOG` (`coordinator.py`):** Flags `active=1` nodes silent longer than `sleep_minutes * stale_multiplier + stale_grace_seconds` (silenced when Monitoring is Paused), resolves `<node>.local` mDNS IPs, buffers live backend logs via `AppLogRingHandler` (`GET /api/logs`), and orchestrates **Open URL** / **System Log** / **Force Reading** / **Restart** / **Check Signal**.
- **`PARMS_WATCHER` (`parms_watcher.py`):** Watches `/data/parms.ini` SHA-256 changes and preserves `<REDACTED>` secrets across dashboard edits.
- **`SMS_ALERTER` (`sms_alerter.py`):** Sends dry-soil alerts (`twilio`, `email_sms`, `webhook`) when active sensors cross `dry_alert_pct` (skipping `no_sensor` / `fault` / paused nodes) and low-battery alerts when battery `%` drops to or below per-node `battery_alert_pct`.
- **`ESPHOME_FLASHER` (`esphome_flasher.py`):** Auto-bumps `substitutions.firmware_version` (`-rN`) whenever device YAML changes, analyzes saved YAML against packaged templates, merges new features/handlers (`merge_yaml_with_latest_template`) while preserving per-node substitutions/`!secret` keys/network overrides/custom blocks, saves standalone configs (`POST /api/esphome/save`), compiles YAML + masked `secrets.yaml` locally or via SSH/SFTP, and flashes over `/dev/ttyACM*` / `/dev/ttyUSB*` or sleep-aware Wi-Fi OTA. Built-in presets include `button: - platform: restart`, `web_server`, `mqtt.log_topic`, and `read_now` / `restart` / `deep_sleep` / `sleep_now` / `rssi_request` handlers.
- **`WEB_SERVER` (`web_server.py`) & Wake-Wait Dialog:** Exposes SSRF-safe authenticated proxy endpoints to each node's ESPHome `web_server` (`GET/POST /api/sensors/{id}/web/...`) and live SSE console (`/api/sensors/{id}/logs/stream`, injecting `webserver_username`/`webserver_password` server-side from `/data/esphome/secrets.yaml`). When a sleeping or offline node does not respond, the UI opens a cancelable **Wake-Wait Spinner Dialog** showing elapsed wait clock (`MM:SS`), configured `sleep_minutes`, last contact timestamp, estimated next wake countdown, and an optional **Queue Keep Awake** toggle; polling `/api/sensors/{id}/probe` every `2s` and automatically resuming the queued action on wake.

---

## 2. MQTT Authentication & Payloads

- **Automatic Service Discovery (Recommended):** Leave `mqtt_password` blank in the add-on **Configuration** tab; Home Assistant Supervisor injects `core-mosquitto` credentials via `bashio::services mqtt`.
- **Manual Override:** Set `mqtt_username` / `mqtt_password` in HA Add-on Options or edit `[mqtt]` in **Edit parms.ini** and restart (`exit 75`).
- **Moisture JSON (`<topic_prefix>/<node_id>/moisture`):** `{ "device_id", "node_name", "firmware_version", "ip_address", "chip", "voltage", "unit", "level", "sensor_present", "diag_reason", "source", "rssi_dbm", "battery_pct", "battery_v", "ts" }`
- **Battery JSON (`<topic_prefix>/<node_id>/battery`):** `{ "device_id", "node_name", "firmware_version", "ip_address", "battery_pct", "battery_v", "rssi_dbm", "ts" }`
- **Signal JSON (`<topic_prefix>/<node_id>/signal`):** `{ "device_id", "node_name", "firmware_version", "ip_address", "chip", "rssi_dbm", "source", "ts" }`

---

## 3. Dry-Soil & Low-Battery SMS Alerts & Cooldowns

- Configure recipients, provider (`twilio`, `email_sms`, `webhook`), dry alert settings (`cooldown_hours`, `hysteresis_pct`), low-battery alert settings (`battery_alert_enabled`, `battery_cooldown_hours`, `battery_hysteresis_pct`), shared `send_window` (default `09:00-19:00`), and `alert_log_retention_days` (default `90`) in **SMS Alerts**.
- Configure each node's **Dry Alert (%)** (`dry_alert_pct`, default `28%`) and **Battery Alert (%)** (`battery_alert_pct`, default `20%`) independently per sensor. Low-battery alerts track their own cooldown (`battery_sms_cooldown_ts`) and recovery hysteresis so dry-soil and low-battery notifications never suppress one another—and work even on `no_sensor` moisture nodes reporting `battery_pct`.
- Secrets (`twilio_auth_token`, `smtp_password`, `webhook_token`) persist in `/data/parms.ini` and render as `<REDACTED>` in API/UI reads.
- Repeat alerts are strictly blocked until `cooldown_hours` (dry soil) or `battery_cooldown_hours` (low battery) elapses; per-sensor **Reset** clears `sms_cooldown_ts` or `battery_sms_cooldown_ts` individually while preserving **Alert Log** history (`alert_logs`). Inside **Alert Log**, **Clear log** deletes all stored `alert_logs` entries immediately (`DELETE /api/sms-alerts/logs`).

---

## 4. ESPHome Compiler, Remote SSH Builds & USB/OTA Flashing

1. **Build Host (`Pi 4B (Local)` vs `Remote Host (SSH)`):**
   - **Pi 4B (Local):** Runs `/opt/esphome-venv` with `compile_process_limit: 1` (`ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT=1`) to avoid Pi 4B OOM kills.
   - **Remote Host (SSH):** Connects over `TCP/22` (`paramiko` + TOFU `known_hosts`) using `[remote_build]` in `/data/parms.ini` (`host`, `port`, `username`, `auth_mode`=`password|ssh_key`, `cache_dir` default `~/.cache/soilmonitor-esphome`, `clean_remote_secrets`). Bootstraps `venv-esphome-<ver>`, caches `PLATFORMIO_CORE_DIR`, strips `compile_process_limit: 1` for multi-core compiles, SFTP-downloads `.bin` files to `/data/esphome/bins/<node>/`, and flashes locally.
2. **Target Method:** Select **USB Serial (Pi 4B)** (`/dev/ttyACM*` / `/dev/ttyUSB*`, `uart: true`) or **Wi-Fi OTA** (`<node>.local` / IP).
3. **Saved YAML Retrieval, Merge, Diff & `secrets.yaml` (`/data/esphome/`, `chmod 600`):**
   - **Retrieve & Detect Updates:** Opening **Flash Firmware** (top `Action ▾`, row **`Actions ▾`**, or **`View / Download YAML → Open in Flash Firmware`**) loads the saved `/data/esphome/<node>.yaml` and compares `firmware_version` and required handlers (`/read_now`, `/restart`, `platform: restart`, `sleep_checker`) against the latest packaged template.
   - **Merge Latest Template & View Diff:** Click **`Merge Latest Template`** (`POST /api/esphome/merge`) to upgrade outdated device YAML cleanly while preserving node-specific `substitutions` (`device_name`, `sleep_minutes`, `run_duration`, `dry_voltage`, `wet_voltage`, `battery_divider_installed`, custom vars), `!secret` references, `wifi.ap.password` / `manual_ip` / `use_address`, and extra custom top-level blocks, then inspect **`View Diff`** before flashing.
   - **Auto-Save Before Compile/Flash (plus Standalone `Save YAML`):** Clicking **`Save YAML`** (`POST /api/esphome/save`) writes to `/data/esphome/<file>.yaml` without compiling. Skipping **`Save YAML`** after merging and clicking **`Build & Flash Device`** / **`Compile Only`** still saves and auto-bumps `firmware_version` (`-rN`) atomically before compiling. Checking **Auto-generate missing `*_api_key` / `*_ota_password` & seed MQTT/webserver** fills in any missing `!secret` keys automatically.
4. **Automatic Sleep-Aware Wi-Fi OTA Flashing:**
   - With **`Auto-handle sleeping device`** enabled for **Wi-Fi OTA**, Sensor Monitor probes the node (`GET /api/sensors/{id}/probe`). If the node is asleep, it immediately queues retained **`Keep Awake`** (`deep_sleep = OFF`), pre-compiles the `.bin` (`compile_only`) on Pi 4B or Remote SSH *while the node is still sleeping*, opens the cancelable **Wake-Wait Spinner Dialog** (with **Try Flash Now Anyway** bypass), automatically runs **`Upload Only`** (`upload_only`) the instant the node checks in, and restores **`Deep Sleep (ON)`** (`keep_awake: false`) once OTA finishes. If a deep-sleep battery node is awake when **Build & Flash** starts, it also holds **`Keep Awake`** across compile so the node cannot fall asleep mid-build.
5. **`esphome-camera` Built-In Preset (`esphome-camera.yaml` — XIAO ESP32-S3 Sense):**
   - Uses two isolated hardware I2C buses (`oled_i2c`: `GPIO5/6` for `SSD1306 128×64` `0x3C`, `camera_i2c`: `GPIO40/39` for `OV2640` `:8080` stream / `:8081` snap) alongside `8MB` Octal PSRAM (`qio_opi`), `Parallax PIR` (`GPIO9` → `GPIO21` LED), `Push Button` (`GPIO2 INPUT_PULLUP`), and MQTT `<topic_prefix>/device1/motion` subscriber.
   - Defaults `vertical_flip: false` and `horizontal_mirror: false`, and exposes live Port `:80` Web UI & Home Assistant controls (**Camera Brightness**, **Camera Contrast**, **Camera Saturation** `-2..2` sliders plus **Camera Vertical Flip** and **Camera Horizontal Mirror** switches via `update_camera_parameters()`).
   - Publishes an immediate `mqtt.on_connect` + 15s `wifi_signal` + `wifi_info` IP heartbeat (`sensor_present: false`, `level: no_sensor`, `firmware_version`), uses `logger: level: INFO` to prevent MQTT debug flooding, streams `log_topic`, and responds to `rssi_request` (`Check` button), `read_now`, and `restart`; MQTT ingestion automatically matches `node_name: esphome-camera` to registered rows such as `camera1`, while `Check` and `Read Now` also fall back directly to ESPHome HTTP `:80` `/sensor/wifi_signal` if MQTT is silent.
   - Uses per-device `!secret esph-camera_*` keys (`api_key`, `ota_password`, `wifi_ssid`, `wifi_password`, `ap_password`) and managed `esp32.framework` defaults without an orphan `platform_version:` key.
6. **Cache Cleanup:** **Clean Build Cache** / **Purge Toolchains** / **Clean All** work for both local Pi 4B caches (`/data/build/`, `/data/esphome/.esphome/`, `/data/esphome/bins/`, `/data/.platformio/`) and remote SSH caches while preserving all `.yaml` and `secrets.yaml` files.
7. **MAX17048 `#5580` Hardware Links:** [Adafruit Learn Guide PDF](https://cdn-learn.adafruit.com/downloads/pdf/adafruit-max17048-lipoly-liion-fuel-gauge-and-battery-monitor.pdf) · [Analog Devices MAX17048/17049 Datasheet PDF](https://www.analog.com/media/en/technical-documentation/data-sheets/max17048-max17049.pdf) · [YouTube Tutorial (@ 1:06)](https://www.youtube.com/watch?v=igxGBNyoMQw&t=66s)
8. **Watertight Enclosure `.scad` & `.stl` Tools:** Use [OpenSCAD Playground (`openscad.ochafik.com`)](https://openscad.ochafik.com/) to view `.scad` files and [DevToolsDaily SCAD → STL Converter (`devtoolsdaily.com/openscad/scad-to-stl`)](https://www.devtoolsdaily.com/openscad/scad-to-stl/) to convert `.scad` files to `.stl` for 3D printing.

---

## 5. Bash Scripts & Standalone Container Packaging

### `sh/getlatest.sh` — Incremental Sync, Secret Preservation & HA Upgrade

```bash
bash sh/getlatest.sh [--haupdate] [--full] [--help]
```

- Reads `[ha_update]` credentials from `~/.config/soil_monitor/parms.ini` or `./parms.ini` (`chmod 600`, newest modification time wins, excluded from git), keeping `soil_monitor/lib/parms.ini` free of secrets before committing/tagging/pushing to `<GITHUB_OWNER>/home-assistant-addons`.
- Tracks synced version in `~/.cache/soilnode_studio/.synced_version` so only changed files download (`--full` forces all files), and non-destructively merges new template sections/keys into your local `parms.ini`.
- With `--haupdate`: SSHes into `<HA_USER>@<HA_HOST>`, resolves `SUPERVISOR_TOKEN`, runs a `240s` `POST http://supervisor/store/reload` (4-attempt retry), creates `ha backups new`, and executes `ha apps update <slug>` (with 5-minute async completion polling).

### `sh/build_and_package.sh` — Standalone Rootless Podman Image Packager

```bash
bash sh/build_and_package.sh [rhel|windows|both]   # default: both
```

- Verifies Python imports, plain `ui/` assets, and first-startup `parms.ini` + SQLite WAL DB creation inside an isolated `.build_venv_soil_monitor`.
- Builds a non-root **RHEL 9.8 (`ubi9/ubi-minimal:9.8`)** Podman image (`yard-soil-monitor:<version>`, UID/GID `1001`, zero Node/npm) with `/opt/venv` for app dependencies, isolated `/opt/esphome-venv`, and standalone `entrypoint.sh` supporting exit-code `75` graceful restarts.
- Emits `dist/soil_monitor/run_rhel.sh` (auto-attaching `/dev/ttyACM*` / `/dev/ttyUSB*`) and optionally `dist/soil_monitor/windows_package/yard-soil-monitor-<version>-windows-amd64.tar` + `run_windows.bat`.

### `ha_addon/soil_monitor/run.sh` — HA Add-on Container Entrypoint

- `with-contenv bashio` wrapper exporting `/data` paths, `PLATFORMIO_CORE_DIR=/data/.platformio`, `ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT=1`, and HA add-on options.
- Resolves MQTT credentials in order: (1) explicit HA add-on `mqtt_password` -> (2) `/data/parms.ini` password -> (3) Supervisor `bashio::services mqtt` -> (4) defaults.
- Loops cleanly whenever `main.py` returns **exit code `75`** so live `/data/parms.ini` edits restart the service without tearing down the container.

---

## 6. `moisture2` Step-by-Step Assembly, Sealing & UI Flashing

> End-to-end build guide for the **Cordless IP67 Blind-Mate `moisture2`** node (**Bare XIAO ESP32-S3**, **MAX17048 `#5580`**, **Capacitive Soil v1.2**, **`XT30U` LiPo Cassette**), supporting both **`v1.0 · Butt-Mate`** and **`v2.1 · 1/2" Collar`**.

1. **Print & Install `14×` Heat-Set Brass Inserts (`M3×4×5`, `ASIN B0CLKCQ2SH`):**
   - Generate `.scad` (`part = "all_laid_out"`), inspect at [`openscad.ochafik.com`](https://openscad.ochafik.com/), convert to `.stl` at [`devtoolsdaily.com/openscad/scad-to-stl`](https://www.devtoolsdaily.com/openscad/scad-to-stl/). Print housing in **PETG/ASA** (`~140 g`) and `usbc_grommet` in **95A TPU** (or cut `2 mm` 50A silicone).
   - At `~220 °C`, press `14× M3×4×5` inserts flush into all `4.2 mm` bores: `4× mcu_lid`, `4× battery_lid`, `2× -X probe_clamp`, `2× -Y usbc_cap`, `2× +X` draw lugs (`v1.0` external lugs / `v2.1` shoulder face).
2. **Soldering (Check Polarity Before Epoxy!):**
   - **MAX17048 `#5580` (no JST-PH `#4714` jumper):** Optionally cut the back `ON` LED trace. Solder bottom header **`VIN → 3V3`** *(never `5V`)*, **`GND → GND`**, **`SDA → D4 (GPIO5)`**, **`SCL → D5 (GPIO6)`** (leave `INT` & `QStart` open). Solder center **`BAT` / `GND`** holes *(verify back `+`/`-` silkscreen)* to post-`XT30U` `BAT+` / `BAT-`.
   - **Capacitive Soil v1.2 (`PH2.0-3P`):** **Black → Top Pin 2 `GND`**, **Red → Top Pin 3 `3V3`** *(never `5V`)*, **Yellow → Bottom `A0 (GPIO1)`**.
   - **`XT30U-M` (Module 1) & `XT30U-F` (Module 2):** On genuine `XT30U` (`ASIN B0D2V8ZN9V`), **Beveled edge = `+` (Red)** and **Flat edge = `-` (Black)**. Solder `~55 mm` Red/Black leads on `XT30U-M` (`+` → XIAO underside `BAT+` & `#5580` `BAT+`; `-` → XIAO `BAT-` & `#5580` `GND`). Trim `3.7V` LiPo (`#2011 2000 mAh` or `#4236 420 mAh`) leads to `~45–55 mm` and solder **Red → Beveled `+`**, **Black → Flat `-`** on `XT30U-F`; shrink-tube cups and verify voltage polarity with a multimeter.
3. **Zip-Tie & Connector Placement (`XT30U` Epoxy Potting):**
   - Thread a small zip tie under the floor strain-relief saddle (`cube([5.5, 9.5, 3.0])`) inside Module 1, capture the `BAT+`/`BAT-` leads cleanly, cinch snug, and clip flush so docking forces never pull XIAO underside pads.
   - Dry-fit `XT30U-M` in Module 1 `+X` with its keyed `5.8 mm` male shroud protruding straight out `+X`, and dry-fit `XT30U-F` **100% flush** in Module 2 `-X`. Pack the inner wells with **Abatron STRUPOXY** 2-part thixotropic gel (keep off gold pins & O-ring grooves) and cure solid.
4. **Device Placement Inside Module 1:**
   - Attach the `+Y` `6.5 mm` (`1/4-36`) RP-SMA bulkhead if used (`v2.1` has an internal counterbore), and click the **`2.4 GHz U.FL`** coax plug flush onto the XIAO before powering.
   - Slide the Capacitive v1.2 blade out the `-X` slot (`24.4 × 3.2 mm`) with the upper SMD electronics safely inside Bay A.
   - Rotate the XIAO **90° sideways** into the printed cradle (`4.8 mm` rails + rear backstop) with **USB-C aimed straight out `-Y`**, and tuck MAX17048 `#5580` insulated inside Bay A below the lid rim.
5. **Cord Placement (`2.5 mm` Buna-N 70A `#102283` + CA Glue):**
   - Cut square ends and butt-glue with Loctite CA glue: **`mcu_lid`** (`~190–210 mm`), **`battery_lid`** (`~160–230 mm`), **`+X XT30U` face groove** (`~50 mm`), plus **`v2.1` only** `360°` radial piston groove on the `1/2"` stepped spigot (`~120–140 mm`). Press flat into each `2.6 × 1.6 mm` groove (light silicone grease helps `v2.1` radial piston slide).
6. **Battery Placement Inside Module 2:**
   - Seat **`2000 mAh #2011`** flat in Bay B, or drop in **`spacer_420mah`** and snap **`420 mAh #4236`** inside. Tuck lead slack clear of the lid O-ring groove.
7. **Port & Lid Sealing (`DIN 912 M3 SS SHCS`, `ASIN B0GCSKJWNF`):**
   - Slip **`probe_clamp`** onto `-X`, pack **Permatex 82180** neutral oxime RTV *(never acetoxy RTV)* around the blade slot, bolt with **`2× M3×8 mm`**, and cure **lid-off 24 h**.
   - Bolt **`mcu_lid`** (`4× M3×8 mm`) and **`battery_lid`** (`4× M3×8 mm`) in an X-pattern (`v2.1` drops flush into top rabbets with `6.2 × 3.2 mm` counterbores). *Leave `-Y usbc_cap` off until after USB-C flashing in step 9.*
8. **Module 1 to Module 2 Connection:**
   - Align the asymmetric **`7.5 mm` hex guide pins** (`+1.5/-1.5 mm Z` stagger engages `1.7 mm` ahead of XT30U), push straight home compressing the `+X XT30U` face O-ring (and `v2.1` radial spigot O-ring), and tighten **`2× M3×14 mm`** draw-bolts *(never `M3×16`)* through `+X` draw-ears (`v1.0`) or by dropping them straight into Module 2's **`26.5 mm` (`+6 mm` beveled) side tool channels** (`v2.1`, sealed behind a solid `2.0 mm` inner wall) until flush.
9. **Configure & Flash `moisture2` in the Sensor Monitor UI:**
   - Open **`Action ▾ → + Add Sensor`**: set `MQTT device_id = moisture2`, Friendly Name, Yard Zone, `Hardware Chip = XIAO ESP32-S3`, `Dry Calibration = 2.45`, `Wet Calibration = 1.05`, `Dry Alert = 28`, `Battery Alert (%) = 20`, `Deep Sleep = 30`, `Moisture Sensor Hardware = Auto-detect`, check **`Sensor Active (Watchdog Enabled)`**, and click **`Save Node`**.
   - Open **`Action ▾ → Flash Firmware`** *(or row `Actions ▾ → Flash Firmware`)*: **`Upload .yaml`** (`moisture2.yaml` from Studio **Firmware Builder**, or pick **`Preset: XIAO ESP32-S3 Soil Node (Default)`**, set **`Save as: moisture2.yaml`**, and click **`Sync YAML to moisture2`**). Keep **`Auto-generate missing *_api_key / *_ota_password & seed MQTT/webserver`** checked and confirm `secrets.yaml`.
   - Plug USB-C from the **Pi 4B** into `-Y`, choose Build Host **`Pi 4B (Local)`** or **`Remote Host (SSH)`**, set Target Method to **`USB Serial (Pi 4B)`**, click **`Rescan USB`** (`/dev/ttyACM*`), and click **`Build & Flash Device`** (or **`Remote Build & Flash Device`**).
   - Once telemetry appears in **Sensor Fleet**, unplug USB, press **`usbc_grommet`** in `-Y`, and bolt **`usbc_cap`** with **`2× M3×8 mm`** (`+ 2× M3` washers on `v1.0`; flush counterbore on `v2.1`). Use **`Wi-Fi OTA`** for all future updates!
