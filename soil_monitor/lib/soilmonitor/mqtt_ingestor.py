"""Async MQTT Ingestor subscribing to uniform tumi/+/moisture JSON payloads."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Optional

from lib.soilmonitor import config as _cfg

try:
    import aiomqtt
except ImportError:  # pragma: no cover
    aiomqtt = None  # type: ignore[assignment]


class MqttIngestorWorker:
    """Subscribes to <topic_prefix>/+/moisture and pushes parsed readings to Coordinator."""

    provider = "MQTT_INGESTOR"

    def __init__(self, coordinator):
        self.coordinator = coordinator

    @staticmethod
    def parse_moisture_payload(topic: str, raw_text: str) -> Optional[dict]:
        """Validate & normalize uniform tumi/<device_id>/moisture JSON payload."""
        try:
            data = json.loads(raw_text)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None

        parts = [p for p in str(topic or "").split("/") if p]
        topic_dev = parts[1] if len(parts) >= 3 else ""
        device_id = str(data.get("device_id") or topic_dev).strip()
        if not device_id:
            return None

        raw_v = data.get("voltage")
        try:
            voltage = round(float(raw_v), 4) if raw_v is not None else None
        except (TypeError, ValueError):
            voltage = None

        raw_rssi = data.get("rssi_dbm")
        try:
            rssi_dbm = int(round(float(raw_rssi))) if raw_rssi is not None else None
        except (TypeError, ValueError):
            rssi_dbm = None

        raw_ts = data.get("ts")
        try:
            ts = int(float(raw_ts)) if raw_ts is not None and int(float(raw_ts)) > 1_600_000_000 else int(time.time())
        except (TypeError, ValueError):
            ts = int(time.time())

        return {
            "device_id": device_id,
            "chip": str(data.get("chip") or "XIAO ESP32-S3").strip(),
            "voltage": voltage,
            "level": str(data.get("level") or "unknown").strip().lower(),
            "source": str(data.get("source") or "mqtt").strip(),
            "rssi_dbm": rssi_dbm,
            "ts": ts,
            "topic": topic,
            "raw_payload": raw_text,
        }

    async def run(self) -> None:
        if not _cfg.MQTT_ENABLED:
            self.coordinator.set_connected(self.provider, False, "Disabled in parms.ini")
            await asyncio.Event().wait()
            return

        if aiomqtt is None:
            self.coordinator.set_connected(self.provider, False, "aiomqtt package missing")
            await asyncio.Event().wait()
            return

        topic_filter = f"{_cfg.MQTT_TOPIC_PREFIX}/+/moisture"
        backoff = 2.0
        while True:
            try:
                client_kwargs = {
                    "hostname": _cfg.MQTT_HOST,
                    "port": int(_cfg.MQTT_PORT),
                    "identifier": _cfg.MQTT_CLIENT_ID,
                }
                if _cfg.MQTT_USER:
                    client_kwargs["username"] = _cfg.MQTT_USER
                if _cfg.MQTT_PASSWORD:
                    client_kwargs["password"] = _cfg.MQTT_PASSWORD

                async with aiomqtt.Client(**client_kwargs) as client:
                    await client.subscribe(topic_filter, qos=0)
                    self.coordinator.set_connected(self.provider, True)
                    backoff = 2.0
                    logging.info("MQTT_SUBSCRIBED host=%s port=%d topic=%s", _cfg.MQTT_HOST, _cfg.MQTT_PORT, topic_filter)

                    async for message in client.messages:
                        try:
                            payload_str = message.payload.decode("utf-8", errors="replace")
                            parsed = self.parse_moisture_payload(str(message.topic), payload_str)
                            if parsed is not None:
                                await self.coordinator.enqueue_mqtt_reading(parsed)
                        except Exception as exc:
                            logging.warning("MQTT_MESSAGE_PARSE_ERROR topic=%s detail=%s", message.topic, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.coordinator.set_connected(
                    self.provider,
                    False,
                    f"{_cfg.MQTT_USER or 'anon'}@{_cfg.MQTT_HOST}:{_cfg.MQTT_PORT} — {exc}",
                )
                logging.warning(
                    "MQTT_RECONNECTING host=%s user=%s backoff_s=%.1f detail=%s",
                    _cfg.MQTT_HOST,
                    _cfg.MQTT_USER,
                    backoff,
                    exc,
                )
                await asyncio.sleep(backoff)
                backoff = min(float(_cfg.MQTT_RECONNECT_MAX_SECONDS), backoff * 1.75)
