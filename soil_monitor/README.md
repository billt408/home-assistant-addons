# Yard Soil Monitor — Home Assistant Add-on

Drop this `soil_monitor/` directory into `github.com/billt408/home-assistant-addons/soil_monitor/`.
Uses a zero-build plain HTML/CSS/JS dashboard (`ui/index.html`, `styles.css`, `charts.js`, `modals.js`, `app.js`) served directly by Python `aiohttp` (no `npm`/Node required), plus a self-contained Debian Bookworm + `esphome` USB/OTA firmware compiler & flasher.
See `DOCS.md` for architecture, `tumi/+/moisture` JSON contract, `lib/parms.ini` options, and ESPHome flashing instructions.
