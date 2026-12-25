"""aiohttp Web Server serving plain HTML/CSS/JS UI (ui/) and /api/* routes for HA Ingress."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import aiohttp
from aiohttp import web

from lib.soilmonitor import config as _cfg
from lib.soilmonitor.esphome_flasher import (
    EspHomeFlasherManager,
    EspHomeValidationError,
    analyze_yaml_template_status,
    get_device_yaml_for_node,
    get_webserver_credentials,
    list_usb_ports,
    merge_yaml_with_latest_template,
    probe_target_device_identity,
    save_secrets_yaml,
)
from lib.soilmonitor.parms_watcher import (
    ParmsValidationError,
    read_redacted_parms_ini,
    read_remote_build_config,
    read_sms_alerts_config,
    save_parms_ini_with_secret_preservation,
    save_remote_build_config,
    save_sms_alerts_config,
)
from lib.soilmonitor.sms_alerter import (
    format_battery_alert_message,
    format_dry_alert_message,
)

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("text/html", ".html")


class SoilWebServer:
    """Async HTTP server compatible with Home Assistant Ingress & direct port access."""

    provider = "WEB_ADMIN_PANEL"

    def __init__(
        self,
        coordinator,
        *,
        host: str = "0.0.0.0",
        port: int = 7124,
        request_restart_fn: Optional[Callable[[str], bool]] = None,
    ):
        self.coordinator = coordinator
        self.host = host
        self.port = int(port)
        self.request_restart_fn = request_restart_fn
        self.flasher = EspHomeFlasherManager()
        plain_ui = _cfg.APP_ROOT / "ui"
        self.ui_dist = plain_ui if (plain_ui / "index.html").is_file() else plain_ui / "dist"

    def create_app(self) -> web.Application:
        app = web.Application(client_max_size=2 * 1024 * 1024)
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_get("/api/state", self.handle_state)
        app.router.add_get("/api/history", self.handle_history)
        app.router.add_get("/api/battery-history", self.handle_battery_history)
        app.router.add_get("/api/wifi-history", self.handle_wifi_history)
        app.router.add_get("/api/temperature-history", self.handle_temperature_history)
        app.router.add_get("/api/sensors", self.handle_list_sensors)
        app.router.add_post("/api/sensors", self.handle_upsert_sensor)
        app.router.add_put("/api/sensors/{device_id}", self.handle_upsert_sensor)
        app.router.add_post("/api/sensors/{device_id}/sms-cooldown/reset", self.handle_reset_sensor_sms_cooldown)
        app.router.add_post("/api/sensors/{device_id}/rssi-check", self.handle_rssi_check)
        app.router.add_get("/api/sensors/{device_id}/probe", self.handle_probe_sensor)
        app.router.add_post("/api/sensors/{device_id}/restart", self.handle_restart_sensor)
        app.router.add_post("/api/sensors/{device_id}/read-now", self.handle_read_now_sensor)
        app.router.add_post("/api/sensors/{device_id}/keep-awake", self.handle_keep_awake_sensor)
        app.router.add_post("/api/sensors/{device_id}/sleep-now", self.handle_sleep_now_sensor)
        app.router.add_post("/api/sensors/{device_id}/active", self.handle_set_sensor_active)
        app.router.add_post("/api/sensors/{device_id}/calibrate", self.handle_calibrate_sensor)
        app.router.add_get("/api/sensors/{device_id}/yaml", self.handle_get_device_yaml)
        app.router.add_get("/api/sensors/{device_id}/system-logs", self.handle_get_device_system_logs)
        app.router.add_get("/api/sensors/{device_id}/system-logs/stream", self.handle_stream_device_system_logs)
        app.router.add_route("*", "/api/sensors/{device_id}/web", self.handle_proxy_device_web)
        app.router.add_route("*", "/api/sensors/{device_id}/web/", self.handle_proxy_device_web)
        app.router.add_route("*", "/api/sensors/{device_id}/web/{subpath:.*}", self.handle_proxy_device_web)
        app.router.add_delete("/api/sensors/{device_id}", self.handle_delete_sensor)
        app.router.add_get("/api/logs", self.handle_get_app_logs)
        app.router.add_get("/api/parms", self.handle_get_parms)
        app.router.add_post("/api/parms", self.handle_save_parms)
        app.router.add_get("/api/sms-alerts", self.handle_get_sms_alerts)
        app.router.add_put("/api/sms-alerts", self.handle_save_sms_alerts)
        app.router.add_get("/api/sms-alerts/logs", self.handle_get_sms_alert_logs)
        app.router.add_delete("/api/sms-alerts/logs", self.handle_clear_sms_alert_logs)
        app.router.add_post("/api/sms-alerts/logs/clear", self.handle_clear_sms_alert_logs)
        app.router.add_post("/api/sms-alerts/test", self.handle_test_sms_alert)
        app.router.add_get("/api/esphome/state", self.handle_esphome_state)
        app.router.add_get("/api/esphome/usb-ports", self.handle_esphome_usb_ports)
        app.router.add_post("/api/esphome/secrets", self.handle_esphome_save_secrets)
        app.router.add_post("/api/esphome/save", self.handle_esphome_save_device)
        app.router.add_post("/api/esphome/merge", self.handle_esphome_merge_template)
        app.router.add_get("/api/esphome/remote-config", self.handle_esphome_get_remote_config)
        app.router.add_post("/api/esphome/remote-config", self.handle_esphome_save_remote_config)
        app.router.add_post("/api/esphome/remote-test", self.handle_esphome_test_remote)
        app.router.add_post("/api/esphome/jobs", self.handle_esphome_start_job)
        app.router.add_get("/api/esphome/jobs/{job_id}", self.handle_esphome_get_job)
        app.router.add_post("/api/esphome/jobs/{job_id}/cancel", self.handle_esphome_cancel_job)
        app.router.add_post("/api/esphome/probe-target", self.handle_esphome_probe_target)
        app.router.add_post("/api/esphome/verify-ota", self.handle_esphome_verify_ota)
        app.router.add_post("/api/esphome/cache/clean", self.handle_esphome_clean_cache)
        app.router.add_get("/api/docs", self.handle_docs)
        app.router.add_post("/api/restart", self.handle_restart)
        app.router.add_post("/api/simulate", self.handle_simulate)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/{tail:.*}", self.handle_static_or_spa)
        return app

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "version": _cfg.APP_VERSION, "run_id": self.coordinator.run_id})

    async def handle_state(self, _request: web.Request) -> web.Response:
        state = await self.coordinator.build_dashboard_state()
        return web.json_response(state)

    async def handle_history(self, request: web.Request) -> web.Response:
        try:
            hours = float(request.query.get("hours", "24"))
        except ValueError:
            hours = 24.0
        start_ts: int | None = None
        end_ts: int | None = None
        try:
            if request.query.get("start_ts"):
                start_ts = int(float(request.query["start_ts"]))
            if request.query.get("end_ts"):
                end_ts = int(float(request.query["end_ts"]))
        except ValueError:
            start_ts = None
            end_ts = None
        raw_ids = request.query.get("device_ids", "")
        ids = [d.strip() for d in raw_ids.split(",") if d.strip()] if raw_ids else None
        hist = await asyncio.to_thread(
            self.coordinator.storage.query_history,
            device_ids=ids,
            hours=hours,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        return web.json_response({"hours": hours, "start_ts": start_ts, "end_ts": end_ts, "series": hist})

    async def handle_battery_history(self, request: web.Request) -> web.Response:
        try:
            hours = float(request.query.get("hours", "24"))
        except ValueError:
            hours = 24.0
        start_ts: int | None = None
        end_ts: int | None = None
        try:
            if request.query.get("start_ts"):
                start_ts = int(float(request.query["start_ts"]))
            if request.query.get("end_ts"):
                end_ts = int(float(request.query["end_ts"]))
        except ValueError:
            start_ts = None
            end_ts = None
        raw_ids = request.query.get("device_ids", "")
        ids = [d.strip() for d in raw_ids.split(",") if d.strip()] if raw_ids else None
        hist = await asyncio.to_thread(
            self.coordinator.storage.query_battery_history,
            device_ids=ids,
            hours=hours,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        return web.json_response({"hours": hours, "start_ts": start_ts, "end_ts": end_ts, "series": hist})

    async def handle_wifi_history(self, request: web.Request) -> web.Response:
        try:
            hours = float(request.query.get("hours", "24"))
        except ValueError:
            hours = 24.0
        start_ts: int | None = None
        end_ts: int | None = None
        try:
            if request.query.get("start_ts"):
                start_ts = int(float(request.query["start_ts"]))
            if request.query.get("end_ts"):
                end_ts = int(float(request.query["end_ts"]))
        except ValueError:
            start_ts = None
            end_ts = None
        raw_ids = request.query.get("device_ids", "")
        ids = [d.strip() for d in raw_ids.split(",") if d.strip()] if raw_ids else None
        hist = await asyncio.to_thread(
            self.coordinator.storage.query_wifi_history,
            device_ids=ids,
            hours=hours,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        return web.json_response({"hours": hours, "start_ts": start_ts, "end_ts": end_ts, "series": hist})

    async def handle_temperature_history(self, request: web.Request) -> web.Response:
        try:
            hours = float(request.query.get("hours", "24"))
        except ValueError:
            hours = 24.0
        start_ts: int | None = None
        end_ts: int | None = None
        try:
            if request.query.get("start_ts"):
                start_ts = int(float(request.query["start_ts"]))
            if request.query.get("end_ts"):
                end_ts = int(float(request.query["end_ts"]))
        except ValueError:
            start_ts = None
            end_ts = None
        raw_ids = request.query.get("device_ids", "")
        ids = [d.strip() for d in raw_ids.split(",") if d.strip()] if raw_ids else None
        hist = await asyncio.to_thread(
            self.coordinator.storage.query_temperature_history,
            device_ids=ids,
            hours=hours,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        return web.json_response({"hours": hours, "start_ts": start_ts, "end_ts": end_ts, "series": hist})

    async def handle_list_sensors(self, _request: web.Request) -> web.Response:
        rows = await asyncio.to_thread(self.coordinator.storage.list_sensors, True)
        return web.json_response({"sensors": rows})

    async def handle_upsert_sensor(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"status": "error", "message": "Expected JSON object."}, status=400)
        route_id = request.match_info.get("device_id")
        if route_id:
            payload["device_id"] = route_id
        try:
            saved = await asyncio.to_thread(self.coordinator.storage.upsert_sensor, payload)
            return web.json_response({"status": "ok", "sensor": saved})
        except ValueError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("UPSERT_SENSOR_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": "Failed to save sensor."}, status=500)

    async def handle_reset_sensor_sms_cooldown(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        sensor = await asyncio.to_thread(self.coordinator.storage.get_sensor, device_id)
        if sensor is None:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        alert_type = "all"
        try:
            if request.can_read_body:
                raw_body = (await request.text()).strip()
                if raw_body:
                    payload = json.loads(raw_body)
                    if isinstance(payload, dict) and payload.get("alert_type"):
                        alert_type = str(payload["alert_type"]).strip().lower()
        except Exception:
            alert_type = "all"
        reset_dry = alert_type in ("all", "dry", "dry_soil", "")
        reset_bat = alert_type in ("all", "battery", "low_battery", "")
        if not reset_dry and not reset_bat:
            reset_dry = True
            reset_bat = True
        if reset_dry:
            await asyncio.to_thread(
                self.coordinator.storage.update_sensor_sms_state,
                device_id,
                sms_armed=True,
                sms_cooldown_ts=0,
            )
        if reset_bat:
            await asyncio.to_thread(
                self.coordinator.storage.update_sensor_battery_sms_state,
                device_id,
                battery_sms_armed=True,
                battery_sms_cooldown_ts=0,
            )
        logging.info("SMS_COOLDOWN_RESET device=%s alert_type=%s", device_id, alert_type)
        return web.json_response(
            {
                "status": "ok",
                "device_id": device_id,
                "alert_type": alert_type,
                "sms_armed": True if reset_dry else bool(sensor.get("sms_armed", 1)),
                "sms_cooldown_ts": None if reset_dry else sensor.get("sms_cooldown_ts"),
                "sms_cooldown_remaining_s": 0 if reset_dry else None,
                "battery_sms_armed": True if reset_bat else bool(sensor.get("battery_sms_armed", 1)),
                "battery_sms_cooldown_ts": None if reset_bat else sensor.get("battery_sms_cooldown_ts"),
                "battery_sms_cooldown_remaining_s": 0 if reset_bat else None,
            }
        )

    async def handle_rssi_check(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            timeout_s = float(request.query.get("timeout_s", "4.5"))
            timeout_s = max(1.0, min(10.0, timeout_s))
        except ValueError:
            timeout_s = 4.5
        try:
            res = await self.coordinator.request_sensor_rssi(device_id, timeout_s=timeout_s)
            if res.get("status") == "error":
                return web.json_response(res, status=503)
            return web.json_response(res)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("RSSI_CHECK_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Wi-Fi signal check failed."}, status=500)

    async def handle_delete_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "")
        purge = request.query.get("purge_history", "false").lower() == "true"
        deleted = await asyncio.to_thread(self.coordinator.storage.delete_sensor, device_id, purge)
        if not deleted:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        return web.json_response({"status": "ok", "deleted": device_id})

    async def handle_get_app_logs(self, request: web.Request) -> web.Response:
        try:
            limit = int(request.query.get("limit", "300"))
        except ValueError:
            limit = 300
        level = request.query.get("level", "").strip()
        device_id = request.query.get("device_id", "").strip()
        q = request.query.get("q", "").strip()
        download = request.query.get("download", "").strip() in ("1", "true", "yes")
        logs = self.coordinator.get_app_logs(limit=limit, level=level, device_id=device_id, q=q)
        if download:
            lines = [
                f"{datetime.fromtimestamp(item['ts']).strftime('%Y-%m-%d %H:%M:%S')} [{item['level']}] {item['message']}"
                for item in logs
            ]
            fname = f"sensor-monitor-app-log{('-' + device_id) if device_id else ''}.txt"
            return web.Response(
                text="\n".join(lines) + ("\n" if lines else ""),
                content_type="text/plain",
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
        return web.json_response(
            {
                "status": "ok",
                "logs": logs,
                "total_count": len(logs),
                "timezone": _cfg.DISPLAY_TZ_NAME,
            }
        )

    async def handle_probe_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            since_ts = int(float(request.query.get("since_ts", "0") or "0"))
        except ValueError:
            since_ts = 0
        try:
            res = await self.coordinator.probe_sensor_online(device_id, since_ts=since_ts)
            return web.json_response({"status": "ok", **res})
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("PROBE_SENSOR_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Probe failed."}, status=500)

    async def handle_restart_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            res = await self.coordinator.restart_sensor(device_id)
            return web.json_response(res)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("RESTART_SENSOR_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Restart request failed."}, status=500)

    async def handle_read_now_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            timeout_s = max(1.5, min(10.0, float(request.query.get("timeout_s", "4.5") or "4.5")))
        except ValueError:
            timeout_s = 4.5
        try:
            res = await self.coordinator.request_sensor_read_now(device_id, timeout_s=timeout_s)
            if res.get("status") == "error":
                return web.json_response(res, status=503)
            return web.json_response(res)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("READ_NOW_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Force reading failed."}, status=500)

    async def handle_keep_awake_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        keep_awake = True
        try:
            if request.can_read_body:
                raw = (await request.text()).strip()
                if raw:
                    payload = json.loads(raw)
                    if isinstance(payload, dict) and "keep_awake" in payload:
                        keep_awake = bool(payload["keep_awake"])
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        try:
            res = await self.coordinator.set_keep_awake(device_id, keep_awake)
            return web.json_response(res)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("KEEP_AWAKE_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Failed to update keep-awake state."}, status=500)

    async def handle_sleep_now_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            res = await self.coordinator.send_sleep_now(device_id)
            return web.json_response(res)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("SLEEP_NOW_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Sleep Now command failed."}, status=500)

    async def handle_set_sensor_active(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        sensor = await asyncio.to_thread(self.coordinator.storage.get_sensor, device_id)
        if sensor is None:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        active = not bool(sensor.get("active", 1))
        try:
            if request.can_read_body:
                raw = (await request.text()).strip()
                if raw:
                    payload = json.loads(raw)
                    if isinstance(payload, dict) and "active" in payload:
                        active = bool(payload["active"])
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        updated = await asyncio.to_thread(self.coordinator.storage.set_sensor_active, device_id, active)
        logging.info("SENSOR_ACTIVE_SET device=%s active=%s", device_id, bool(active))
        return web.json_response({"status": "ok", "device_id": device_id, "active": bool(active), "sensor": updated})

    async def handle_calibrate_sensor(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        target = str(payload.get("target") or "").strip().lower()
        raw_v = payload.get("voltage")
        voltage = float(raw_v) if raw_v is not None and raw_v != "" else None
        try:
            res = await asyncio.to_thread(self.coordinator.storage.calibrate_sensor_point, device_id, target, voltage)
            logging.info(
                "SENSOR_CALIBRATED device=%s target=%s voltage=%.3f dry_v=%.3f wet_v=%.3f",
                device_id,
                res["target"],
                res["captured_voltage"],
                res["dry_v"],
                res["wet_v"],
            )
            return web.json_response({"status": "ok", **res})
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except ValueError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("CALIBRATE_SENSOR_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Calibration failed."}, status=500)

    async def handle_get_device_yaml(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        sensor = await asyncio.to_thread(self.coordinator.storage.get_sensor, device_id)
        if sensor is None:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        info = await asyncio.to_thread(get_device_yaml_for_node, device_id, str(sensor.get("chip") or ""))
        status_meta = analyze_yaml_template_status(
            info["content"],
            filename=info["filename"],
            chip=str(sensor.get("chip") or ""),
            device_id=device_id,
        )
        download = request.query.get("download", "").strip() in ("1", "true", "yes")
        if download:
            return web.Response(
                text=info["content"],
                content_type="text/yaml",
                headers={"Content-Disposition": f'attachment; filename="{info["filename"]}"'},
            )
        return web.json_response({"status": "ok", "device_id": device_id, **info, "template_status": status_meta})

    async def handle_get_device_system_logs(self, request: web.Request) -> web.Response:
        device_id = request.match_info.get("device_id", "").strip()
        download = request.query.get("download", "").strip() in ("1", "true", "yes")
        try:
            res = await self.coordinator.fetch_system_logs(device_id, live_seconds=1.3)
        except KeyError:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        except Exception as exc:
            logging.error("SYSTEM_LOGS_ERROR device=%s detail=%s", device_id, exc)
            return web.json_response({"status": "error", "message": "Failed to fetch device logs."}, status=500)
        if download:
            combined = list(res.get("cached_lines") or []) + list(res.get("live_lines") or [])
            lines = [
                f"{datetime.fromtimestamp(item['ts']).strftime('%Y-%m-%d %H:%M:%S')} [{item['source']}] {item['line']}"
                for item in combined
            ]
            fname = f"{device_id}-system-log.txt"
            return web.Response(
                text="\n".join(lines) + ("\n" if lines else ""),
                content_type="text/plain",
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
        return web.json_response(res)

    async def handle_stream_device_system_logs(self, request: web.Request) -> web.StreamResponse:
        device_id = request.match_info.get("device_id", "").strip()
        sensor = await asyncio.to_thread(self.coordinator.storage.get_sensor, device_id)
        if sensor is None:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        resp = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
        await resp.prepare(request)

        async def _send_event(ev_type: str, payload: dict) -> bool:
            try:
                data = f"event: {ev_type}\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                await resp.write(data)
                return True
            except Exception:
                return False

        ip = await self.coordinator.resolve_safe_node_ip(sensor)
        if not ip:
            await _send_event("status", {"online": False, "message": "Node IP unknown"})
            return resp

        user, pw = await asyncio.to_thread(get_webserver_credentials)
        url = f"http://{ip}/events"
        timeout = aiohttp.ClientTimeout(total=None, connect=2.0, sock_read=30.0)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                auth_obj = aiohttp.BasicAuth(user, pw) if (user or pw) else None
                async with session.get(url, auth=auth_obj, allow_redirects=False) as upstream:
                    active_resp = upstream
                    if upstream.status == 401:
                        www_auth = upstream.headers.get("WWW-Authenticate", "")
                        digest = self.coordinator._build_digest_header(www_auth, "GET", "/events", user, pw)
                        if digest:
                            active_resp = await session.get(
                                url, headers={"Authorization": digest}, allow_redirects=False
                            )
                    if active_resp.status >= 400:
                        await _send_event("status", {"online": False, "message": f"ESPHome /events returned HTTP {active_resp.status}"})
                        return resp
                    await _send_event("status", {"online": True, "ip_address": ip})
                    event_name = "message"
                    while True:
                        raw_line = await active_resp.content.readline()
                        if not raw_line:
                            break
                        txt = raw_line.decode("utf-8", errors="replace").strip("\r\n")
                        if txt.startswith("event:"):
                            event_name = txt[6:].strip()
                        elif txt.startswith("data:"):
                            data_val = txt[5:].strip()
                            if event_name == "log" and data_val:
                                ok = await _send_event(
                                    "log",
                                    {"ts": int(time.time()), "line": re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", data_val)[:1200], "source": "esphome_live"},
                                )
                                if not ok:
                                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await _send_event("status", {"online": False, "message": str(exc)})
        return resp

    async def handle_proxy_device_web(self, request: web.Request) -> web.StreamResponse:
        device_id = request.match_info.get("device_id", "").strip()
        subpath_raw = request.match_info.get("subpath", "")
        sensors = await asyncio.to_thread(self.coordinator.storage.list_sensors, True)
        sensor = next((s for s in sensors if s["device_id"] == device_id), None)
        if sensor is None:
            return web.json_response({"status": "error", "message": "Sensor not found."}, status=404)
        try:
            safe_path = self.coordinator.sanitize_web_subpath(subpath_raw)
        except ValueError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)

        # Stream SSE /events transparently if requested from proxied ESPHome page
        if safe_path == "/events":
            ip = await self.coordinator.resolve_safe_node_ip(sensor)
            if not ip:
                return web.Response(status=503, text="Node offline or IP unknown")
            user, pw = await asyncio.to_thread(get_webserver_credentials)
            url = f"http://{ip}/events"
            stream_resp = web.StreamResponse(
                status=200,
                headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
            await stream_resp.prepare(request)
            try:
                timeout = aiohttp.ClientTimeout(total=None, connect=2.0, sock_read=35.0)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    auth_obj = aiohttp.BasicAuth(user, pw) if (user or pw) else None
                    async with session.get(url, auth=auth_obj, allow_redirects=False) as up:
                        if up.status == 401:
                            digest = self.coordinator._build_digest_header(up.headers.get("WWW-Authenticate", ""), "GET", "/events", user, pw)
                            if digest:
                                async with session.get(url, headers={"Authorization": digest}, allow_redirects=False) as up2:
                                    async for chunk in up2.content.iter_chunked(1024):
                                        await stream_resp.write(chunk)
                                return stream_resp
                        async for chunk in up.content.iter_chunked(1024):
                            await stream_resp.write(chunk)
            except Exception:
                pass
            return stream_resp

        body: Optional[bytes] = None
        if request.method in ("POST", "PUT", "PATCH") and request.can_read_body:
            body = await request.read()
        try:
            status, headers, raw, _ip = await self.coordinator.request_node_http(
                sensor,
                subpath=safe_path,
                method=request.method,
                query_string=request.query_string,
                body=body,
                timeout_s=4.0,
            )
        except Exception as exc:
            meta = self.coordinator._build_sleep_meta(sensor, device_id)
            return web.json_response(
                {"status": "sleeping", "message": f"Node web server unreachable: {exc}", **meta},
                status=502,
            )

        ctype = str(headers.get("Content-Type") or "application/octet-stream").split(";")[0].strip()
        if ctype == "text/html" and raw:
            try:
                html_text = raw.decode("utf-8", errors="replace")
                # Keep root-relative URLs inside the Ingress proxy path cleanly
                html_text = re.sub(r'(src|href|action)=["\']/(?!/)', r'\1="./', html_text)
                html_text = html_text.replace("'/events'", "'./events'").replace('"/events"', '"./events"')
                return web.Response(text=html_text, status=status, content_type="text/html")
            except Exception:
                pass
        return web.Response(body=raw, status=status, content_type=ctype or "application/octet-stream")

    async def handle_get_parms(self, _request: web.Request) -> web.Response:
        data = await asyncio.to_thread(read_redacted_parms_ini)
        return web.json_response(data)

    async def handle_save_parms(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            text = str(payload.get("content") or "")
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        try:
            res = await asyncio.to_thread(save_parms_ini_with_secret_preservation, text)
            return web.json_response(res)
        except ParmsValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc), "errors": exc.errors}, status=400)
        except Exception as exc:
            logging.error("SAVE_PARMS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_get_sms_alerts(self, _request: web.Request) -> web.Response:
        data = await asyncio.to_thread(read_sms_alerts_config)
        if self.coordinator.sms_worker is not None:
            data["status"] = self.coordinator.sms_worker.status_snapshot()
        return web.json_response(data)

    async def handle_save_sms_alerts(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            saved = await asyncio.to_thread(save_sms_alerts_config, payload)
            try:
                await asyncio.to_thread(
                    self.coordinator.storage.prune_alert_logs,
                    _cfg.SMS_ALERT_LOG_RETENTION_DAYS,
                )
            except Exception as prune_exc:
                logging.warning("ALERT_LOG_PRUNE_ON_SAVE_ERROR detail=%s", prune_exc)
            if self.coordinator.sms_worker is not None:
                self.coordinator.set_connected(
                    "SMS_ALERTER",
                    True,
                    "" if _cfg.SMS_ENABLED else "Standby (SMS alerts disabled)",
                )
            return web.json_response({"status": "ok", "config": saved})
        except (ParmsValidationError, ValueError) as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("SAVE_SMS_ALERTS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_get_sms_alert_logs(self, request: web.Request) -> web.Response:
        try:
            limit = int(request.query.get("limit", "200"))
        except ValueError:
            limit = 200
        days: Optional[int] = None
        if request.query.get("days"):
            try:
                days = max(1, int(request.query["days"]))
            except ValueError:
                days = None
        device_id = request.query.get("device_id", "").strip() or None
        try:
            data = await asyncio.to_thread(
                self.coordinator.storage.query_alert_logs,
                limit=limit,
                days=days,
                device_id=device_id,
            )
            return web.json_response(
                {
                    "status": "ok",
                    "logs": data["entries"],
                    "total_count": data["total_count"],
                    "retention_days": int(_cfg.SMS_ALERT_LOG_RETENTION_DAYS),
                    "timezone": _cfg.DISPLAY_TZ_NAME,
                }
            )
        except Exception as exc:
            logging.error("GET_SMS_ALERT_LOGS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_clear_sms_alert_logs(self, _request: web.Request) -> web.Response:
        try:
            deleted = await asyncio.to_thread(self.coordinator.storage.clear_alert_logs)
            logging.info("SMS_ALERT_LOGS_CLEARED deleted=%d", deleted)
            return web.json_response({"status": "ok", "deleted": deleted, "total_count": 0})
        except Exception as exc:
            logging.error("CLEAR_SMS_ALERT_LOGS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_test_sms_alert(self, request: web.Request) -> web.Response:
        recipients_override: Optional[list[str]] = None
        alert_type = "dry_soil"
        try:
            if request.can_read_body:
                raw_body = (await request.text()).strip()
                if raw_body:
                    payload = json.loads(raw_body)
                    if isinstance(payload, dict):
                        if payload.get("alert_type"):
                            raw_t = str(payload["alert_type"]).strip().lower()
                            if raw_t in ("low_battery", "battery"):
                                alert_type = "low_battery"
                        if isinstance(payload.get("recipients"), list):
                            recipients_override = [
                                str(x).strip() for x in payload["recipients"] if str(x).strip()
                            ]
                        elif payload.get("recipient"):
                            one = str(payload["recipient"]).strip()
                            if one:
                                recipients_override = [one]
        except Exception:
            recipients_override = None

        sensors = await asyncio.to_thread(self.coordinator.storage.list_sensors, True)
        first = sensors[0] if sensors else {}
        if alert_type == "low_battery":
            bat_thresh = float(first.get("battery_alert_pct") if first.get("battery_alert_pct") is not None else 20.0)
            bat_pct = round(max(2.0, bat_thresh - 4.0), 1)
            sample = {
                "alert_type": "low_battery",
                "device_id": first.get("device_id") or "moisture1",
                "friendly_name": first.get("friendly_name") or "Front Tomato Bed",
                "zone": first.get("zone") or "Raised Beds",
                "chip": first.get("chip") or "XIAO ESP32-S3",
                "battery_alert_pct": bat_thresh,
                "battery_pct": bat_pct,
                "battery_v": round(3.30 + (bat_pct / 100.0) * 0.90, 2),
                "rssi_dbm": first.get("last_rssi_dbm") if first.get("last_rssi_dbm") is not None else -58,
                "ts": int(time.time()),
            }
        else:
            sample = {
                "alert_type": "dry_soil",
                "device_id": first.get("device_id") or "moisture1",
                "friendly_name": first.get("friendly_name") or "Front Tomato Bed",
                "zone": first.get("zone") or "Raised Beds",
                "chip": first.get("chip") or "XIAO ESP32-S3",
                "dry_v": first.get("dry_v") or 2.45,
                "wet_v": first.get("wet_v") or 1.05,
                "dry_alert_pct": first.get("dry_alert_pct") or 28.0,
                "moisture_pct": round(max(5.0, float(first.get("dry_alert_pct") or 28.0) - 4.5), 1),
                "voltage": 2.11,
                "level": "dry",
                "rssi_dbm": first.get("last_rssi_dbm") if first.get("last_rssi_dbm") is not None else -58,
                "ts": int(time.time()),
            }
        if self.coordinator.sms_worker is None:
            return web.json_response({"status": "error", "message": "SMS worker unavailable."}, status=500)
        try:
            res = await self.coordinator.sms_worker.dispatch_message(
                sample,
                is_test=True,
                recipients_override=recipients_override,
            )
            status_code = 200 if res.get("status") in ("ok", "partial") else 400
            return web.json_response(res, status=status_code)
        except Exception as exc:
            preview = (
                format_battery_alert_message(sample, is_test=True)
                if alert_type == "low_battery"
                else format_dry_alert_message(sample, is_test=True)
            )
            return web.json_response(
                {
                    "status": "error",
                    "message": str(exc),
                    "preview_message": preview,
                },
                status=400,
            )

    async def handle_esphome_state(self, _request: web.Request) -> web.Response:
        try:
            snap = await asyncio.to_thread(self.flasher.state_snapshot)
            return web.json_response({"status": "ok", **snap})
        except Exception as exc:
            logging.error("ESPHOME_STATE_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_usb_ports(self, _request: web.Request) -> web.Response:
        ports = await asyncio.to_thread(list_usb_ports)
        return web.json_response({"status": "ok", "usb_ports": ports})

    async def handle_esphome_save_secrets(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            text = str((payload or {}).get("content") or "")
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        try:
            saved = await asyncio.to_thread(save_secrets_yaml, text)
            return web.json_response({"status": "ok", "secrets": saved})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("ESPHOME_SAVE_SECRETS_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_get_remote_config(self, _request: web.Request) -> web.Response:
        try:
            data = await asyncio.to_thread(read_remote_build_config)
            return web.json_response({"status": "ok", "remote_build": data})
        except Exception as exc:
            logging.error("ESPHOME_GET_REMOTE_CONFIG_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_save_remote_config(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            saved = await asyncio.to_thread(save_remote_build_config, payload)
            return web.json_response({"status": "ok", "remote_build": saved})
        except (ParmsValidationError, ValueError) as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("ESPHOME_SAVE_REMOTE_CONFIG_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_test_remote(self, request: web.Request) -> web.Response:
        payload: Optional[dict] = None
        try:
            if request.can_read_body:
                raw_body = (await request.text()).strip()
                if raw_body:
                    parsed = json.loads(raw_body)
                    if not isinstance(parsed, dict):
                        raise ValueError("Expected JSON object.")
                    payload = parsed
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            info = await asyncio.to_thread(self.flasher.test_remote_host, payload)
            return web.json_response({"status": "ok", "remote": info})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.warning("ESPHOME_REMOTE_TEST_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=502)

    async def handle_esphome_save_device(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            res = await asyncio.to_thread(
                self.flasher.save_device_yaml,
                filename=str(payload.get("filename") or "moisture4.yaml"),
                device_yaml=str(payload.get("device_yaml") or ""),
                secrets_yaml=payload.get("secrets_yaml"),
                auto_fill_secrets=bool(payload.get("auto_fill_secrets", True)),
                bump_fw=bool(payload.get("bump_fw", True)),
            )
            logging.info(
                "ESPHOME_DEVICE_YAML_SAVED file=%s fw=%s",
                res["filename"],
                res.get("firmware_version"),
            )
            return web.json_response({"status": "ok", **res})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("ESPHOME_SAVE_YAML_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_merge_template(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            res = await asyncio.to_thread(
                merge_yaml_with_latest_template,
                str(payload.get("device_yaml") or ""),
                filename=str(payload.get("filename") or ""),
                preset_id=str(payload.get("preset_id") or ""),
                chip=str(payload.get("chip") or ""),
                device_id=str(payload.get("device_id") or ""),
            )
            return web.json_response({"status": "ok", **res})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.error("ESPHOME_MERGE_YAML_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_start_job(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        try:
            remote_cfg = payload.get("remote_config")
            job = await self.flasher.start_job(
                mode=str(payload.get("mode") or "compile_and_flash"),
                filename=str(payload.get("filename") or "moisture4.yaml"),
                device_yaml=str(payload.get("device_yaml") or ""),
                secrets_yaml=payload.get("secrets_yaml"),
                target_device=str(payload.get("target_device") or ""),
                auto_fill_secrets=bool(payload.get("auto_fill_secrets", True)),
                build_host=str(payload.get("build_host") or "local"),
                remote_config=remote_cfg if isinstance(remote_cfg, dict) else None,
            )
            return web.json_response({"status": "ok", "job": job})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=409)
        except Exception as exc:
            logging.error("ESPHOME_START_JOB_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_get_job(self, request: web.Request) -> web.Response:
        job_id = request.match_info.get("job_id", "").strip()
        job = self.flasher.get_job(job_id)
        if job is None:
            return web.json_response({"status": "error", "message": "Job not found."}, status=404)
        return web.json_response({"status": "ok", "job": job})

    async def handle_esphome_cancel_job(self, request: web.Request) -> web.Response:
        job_id = request.match_info.get("job_id", "").strip()
        cancelled = await self.flasher.cancel_job(job_id)
        if not cancelled:
            return web.json_response({"status": "error", "message": "No running job with that ID."}, status=404)
        return web.json_response({"status": "ok", "job": self.flasher.get_job(job_id)})

    async def handle_esphome_probe_target(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        target_device = str(payload.get("target_device") or "").strip()
        expected_name = str(payload.get("expected_name") or "").strip()
        if not target_device:
            return web.json_response(
                {"status": "error", "message": "Select a USB serial port or enter an OTA hostname/IP first."},
                status=400,
            )
        active_job = self.flasher.get_job(self.flasher._active_job_id or "")
        if active_job and active_job.get("status") == "running" and target_device.startswith("/dev/"):
            return web.json_response(
                {"status": "error", "message": "Cannot probe USB port while a build/flash job is running."},
                status=409,
            )
        try:
            sensors = await asyncio.to_thread(self.coordinator.storage.list_sensors, True)
            res = await asyncio.to_thread(
                probe_target_device_identity,
                target_device,
                expected_name=expected_name,
                known_sensors=sensors,
            )
            return web.json_response(res)
        except Exception as exc:
            logging.warning("ESPHOME_PROBE_TARGET_WARN target=%s detail=%s", target_device, exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_verify_ota(self, request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected JSON object.")
        except Exception as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        raw_pw = payload.get("password")
        candidate_pw = str(raw_pw) if raw_pw is not None else None
        try:
            res = await asyncio.to_thread(
                self.flasher.verify_ota_credentials,
                target_device=str(payload.get("target_device") or ""),
                device_yaml=str(payload.get("device_yaml") or ""),
                filename=str(payload.get("filename") or ""),
                candidate_password=candidate_pw,
            )
            logging.info(
                "ESPHOME_OTA_VERIFY target=%s key=%s status=%s saved=%s",
                res.get("target_device"),
                res.get("secret_key"),
                res.get("status"),
                bool(res.get("saved_to_secrets")),
            )
            return web.json_response(res)
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            logging.warning("ESPHOME_OTA_VERIFY_WARN detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_esphome_clean_cache(self, request: web.Request) -> web.Response:
        scope = "build"
        target = "local"
        node_name = None
        remote_cfg: Optional[dict] = None
        try:
            if request.can_read_body:
                raw_body = (await request.text()).strip()
                if raw_body:
                    payload = json.loads(raw_body)
                    if isinstance(payload, dict):
                        scope = str(payload.get("scope") or "build")
                        target = str(payload.get("target") or "local").strip().lower()
                        if payload.get("node_name"):
                            node_name = str(payload.get("node_name"))
                        if isinstance(payload.get("remote_config"), dict):
                            remote_cfg = payload.get("remote_config")
        except Exception:
            return web.json_response({"status": "error", "message": "Invalid JSON body."}, status=400)
        try:
            if target == "remote":
                res = await asyncio.to_thread(
                    self.flasher.clean_remote_cache,
                    scope=scope,
                    override=remote_cfg,
                )
                logging.info(
                    "ESPHOME_REMOTE_CACHE_CLEANED scope=%s freed=%s",
                    res["scope"],
                    res["freed_human"],
                )
                return web.json_response({"status": "ok", "target": "remote", **res})
            res = await asyncio.to_thread(self.flasher.clean_cache, scope=scope, node_name=node_name)
            logging.info("ESPHOME_CACHE_CLEANED scope=%s freed=%s", res["scope"], res["freed_human"])
            return web.json_response({"status": "ok", "target": "local", **res})
        except EspHomeValidationError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"status": "error", "message": str(exc)}, status=409)
        except Exception as exc:
            logging.error("ESPHOME_CACHE_CLEAN_ERROR detail=%s", exc)
            return web.json_response({"status": "error", "message": str(exc)}, status=500)

    async def handle_docs(self, _request: web.Request) -> web.Response:
        docs: list[dict[str, str]] = []
        for candidate in ("README.md", "DOCS.md"):
            fp = _cfg.APP_ROOT / candidate
            if fp.is_file():
                docs.append({"id": candidate, "title": candidate, "content": fp.read_text(encoding="utf-8", errors="replace")})
        return web.json_response({"docs": docs})

    async def handle_restart(self, _request: web.Request) -> web.Response:
        if callable(self.request_restart_fn):
            ok = bool(self.request_restart_fn("dashboard_request"))
            return web.json_response({"status": "ok" if ok else "pending", "restarting": ok})
        return web.json_response({"status": "error", "message": "Restart hook unavailable."}, status=500)

    async def handle_simulate(self, request: web.Request) -> web.Response:
        """Optional test helper to inject a sample uniform tumi/<id>/moisture reading."""
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        dev_id = str((payload or {}).get("device_id") or "moisture1").strip()
        voltage = float((payload or {}).get("voltage") or round(random.uniform(1.15, 2.25), 3))
        bat_pct = float((payload or {}).get("battery_pct") or round(random.uniform(74.0, 96.0), 1))
        bat_v = float((payload or {}).get("battery_v") or round(3.30 + (bat_pct / 100.0) * 0.90, 3))
        temp_f = float((payload or {}).get("temp_f") or round(random.uniform(64.0, 82.5), 1))
        temp_c = round((temp_f - 32.0) * 5.0 / 9.0, 2)
        sim_ip = str((payload or {}).get("ip_address") or f"192.168.1.{140 + (sum(ord(c) for c in dev_id) % 40)}").strip()
        sim_nn = str((payload or {}).get("node_name") or dev_id).strip()
        sim_fw = str((payload or {}).get("firmware_version") or _cfg.APP_VERSION).strip()
        msg = {
            "kind": "moisture",
            "device_id": dev_id,
            "chip": str((payload or {}).get("chip") or "XIAO ESP32-S3"),
            "voltage": voltage,
            "battery_pct": bat_pct,
            "battery_v": bat_v,
            "temp_f": temp_f,
            "temp_c": temp_c,
            "level": "moist",
            "source": f"{dev_id.replace('-', '_')}_soil_moisture_raw",
            "rssi_dbm": int((payload or {}).get("rssi_dbm") or random.randint(-76, -48)),
            "ip_address": sim_ip,
            "node_name": sim_nn,
            "firmware_version": sim_fw,
            "ts": int(time.time()),
            "topic": f"{_cfg.MQTT_TOPIC_PREFIX}/{dev_id}/moisture",
            "raw_payload": json.dumps(
                {
                    "device_id": dev_id,
                    "node_name": sim_nn,
                    "ip_address": sim_ip,
                    "firmware_version": sim_fw,
                    "voltage": voltage,
                    "battery_pct": bat_pct,
                    "battery_v": bat_v,
                    "temp_f": temp_f,
                    "temp_c": temp_c,
                }
            ),
        }
        await self.coordinator.enqueue_mqtt_reading(msg)
        return web.json_response({"status": "ok", "queued": msg})

    async def handle_index(self, _request: web.Request) -> web.Response:
        index_path = self.ui_dist / "index.html"
        if index_path.is_file():
            return web.FileResponse(
                index_path,
                headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
            )
        return web.Response(
            text="Sensor Monitor backend running. Expected ui/index.html to serve frontend.",
            content_type="text/plain",
        )

    async def handle_static_or_spa(self, request: web.Request) -> web.Response:
        rel = request.match_info.get("tail", "").lstrip("/")
        if rel.startswith("api/"):
            return web.json_response({"status": "error", "message": "Unknown API endpoint."}, status=404)
        candidate = (self.ui_dist / rel).resolve()
        try:
            dist_resolved = self.ui_dist.resolve()
            if str(candidate).startswith(str(dist_resolved)) and candidate.is_file():
                ctype, _ = mimetypes.guess_type(str(candidate))
                headers = {"Content-Type": ctype or "application/octet-stream"}
                if candidate.suffix in (".html", ".js", ".css"):
                    headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
                return web.FileResponse(candidate, headers=headers)
        except Exception:
            pass
        return await self.handle_index(request)

    async def run(self) -> None:
        app = self.create_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()
        self.coordinator.set_connected(self.provider, True)
        logging.info("WEB_ADMIN_LISTENING url=http://%s:%d dist=%s", self.host, self.port, self.ui_dist)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
