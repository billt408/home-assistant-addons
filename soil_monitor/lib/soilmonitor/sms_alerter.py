"""Async SMS Dry-Soil Alert Worker supporting Twilio, Email-to-SMS (SMTP), and Webhook."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
import time
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Optional

import aiohttp

from lib.soilmonitor import config as _cfg


def format_dry_alert_message(outcome: dict[str, Any], *, is_test: bool = False) -> str:
    """Format a complete SMS containing location, timestamp, and all sensor readings."""
    site = _cfg.SITE_NAME or "Yard Soil Monitor"
    dev_id = str(outcome.get("device_id") or "moisture1")
    name = str(outcome.get("friendly_name") or dev_id)
    zone = str(outcome.get("zone") or "Garden")
    chip = str(outcome.get("chip") or "XIAO ESP32-S3")
    ts = int(outcome.get("ts") or time.time())
    local_dt = datetime.fromtimestamp(ts, tz=_cfg.DISPLAY_TZ)
    dt_str = local_dt.strftime("%Y-%m-%d %H:%M:%S %Z")

    pct = outcome.get("moisture_pct")
    pct_str = f"{float(pct):.1f}%" if pct is not None else "N/A"
    alert_pct = outcome.get("dry_alert_pct")
    alert_str = f"{float(alert_pct):.1f}%" if alert_pct is not None else "28.0%"
    volt = outcome.get("voltage")
    volt_str = f"{float(volt):.3f} V" if volt is not None else "--"
    dry_v = float(outcome.get("dry_v") or 2.45)
    wet_v = float(outcome.get("wet_v") or 1.05)
    level = str(outcome.get("level") or "dry").upper()
    rssi = outcome.get("rssi_dbm")
    rssi_str = f"{int(rssi)} dBm" if rssi is not None else "--"

    prefix = "[TEST ALERT] " if is_test else ""
    return (
        f"{prefix}[{site}] DRY SOIL ALERT\n"
        f"Location: {zone} - {name} ({dev_id})\n"
        f"Date/Time: {dt_str}\n"
        f"Moisture: {pct_str} (Threshold <= {alert_str})\n"
        f"Voltage: {volt_str} (Dry={dry_v:.2f}V / Wet={wet_v:.2f}V)\n"
        f"State: {level} | Chip: {chip} | RSSI: {rssi_str}"
    )


class SmsAlerterWorker:
    """Async consumer sending dry-territory text messages with cooldown & hysteresis."""

    provider = "SMS_ALERTER"

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self.last_alert_ts: Optional[int] = None
        self.last_alert_summary: Optional[str] = None
        self.last_error: Optional[str] = None
        self.alerts_sent_count = 0

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "enabled": bool(_cfg.SMS_ENABLED),
            "provider": _cfg.SMS_PROVIDER,
            "recipient_count": len(_cfg.SMS_RECIPIENTS),
            "recipients": list(_cfg.SMS_RECIPIENTS),
            "cooldown_hours": _cfg.SMS_COOLDOWN_HOURS,
            "hysteresis_pct": _cfg.SMS_HYSTERESIS_PCT,
            "alerts_sent_count": self.alerts_sent_count,
            "last_alert_ts": self.last_alert_ts,
            "last_alert_summary": self.last_alert_summary,
            "last_error": self.last_error,
        }

    async def evaluate_reading(self, outcome: dict[str, Any]) -> None:
        """Check whether an ingested reading crossed into dry territory or recovered."""
        if not outcome.get("registered") or not outcome.get("active", True):
            return
        dev_id = str(outcome.get("device_id") or "")
        pct = outcome.get("moisture_pct")
        if not dev_id or pct is None:
            return

        dry_thresh = float(outcome.get("dry_alert_pct") or 28.0)
        hysteresis = max(0.0, float(_cfg.SMS_HYSTERESIS_PCT))
        armed = bool(outcome.get("sms_armed", True))
        last_sms_ts = int(outcome.get("last_dry_sms_ts") or 0)
        now_ts = int(outcome.get("ts") or time.time())
        cooldown_s = max(900.0, float(_cfg.SMS_COOLDOWN_HOURS) * 3600.0)

        # Recover above dry threshold + hysteresis -> re-arm for next drying event
        if float(pct) >= (dry_thresh + hysteresis):
            if not armed:
                await asyncio.to_thread(
                    self.coordinator.storage.update_sensor_sms_state,
                    dev_id,
                    sms_armed=True,
                )
            return

        # Below or equal to dry alert threshold -> check enabled, armed or cooldown elapsed
        if float(pct) <= dry_thresh and _cfg.SMS_ENABLED and _cfg.SMS_RECIPIENTS:
            cooldown_elapsed = (now_ts - last_sms_ts) >= cooldown_s
            if armed or cooldown_elapsed:
                await asyncio.to_thread(
                    self.coordinator.storage.update_sensor_sms_state,
                    dev_id,
                    sms_armed=False,
                    last_dry_sms_ts=now_ts,
                )
                try:
                    self._queue.put_nowait(dict(outcome))
                except asyncio.QueueFull:
                    logging.warning("SMS_ALERT_QUEUE_FULL dropping alert for %s", dev_id)

    async def _send_via_twilio(self, recipients: list[str], body: str) -> dict[str, Any]:
        sid = _cfg.SMS_TWILIO_ACCOUNT_SID.strip()
        token = _cfg.SMS_TWILIO_AUTH_TOKEN.strip()
        from_num = _cfg.SMS_TWILIO_FROM_NUMBER.strip()
        if not sid or not token or not from_num:
            raise ValueError("Twilio requires Account SID, Auth Token, and From Number.")

        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
        auth = aiohttp.BasicAuth(sid, token)
        sent: list[str] = []
        errors: list[str] = []
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, auth=auth) as session:
            for number in recipients:
                try:
                    async with session.post(url, data={"To": number, "From": from_num, "Body": body}) as resp:
                        if 200 <= resp.status < 300:
                            sent.append(number)
                        else:
                            txt = await resp.text()
                            errors.append(f"{number}: HTTP {resp.status} {txt[:120]}")
                except Exception as exc:
                    errors.append(f"{number}: {exc}")
        return {"sent": sent, "errors": errors}

    def _send_via_email_sms_sync(self, recipients: list[str], subject: str, body: str) -> dict[str, Any]:
        host = _cfg.SMS_SMTP_HOST.strip()
        port = int(_cfg.SMS_SMTP_PORT or 587)
        user = _cfg.SMS_SMTP_USERNAME.strip()
        password = _cfg.SMS_SMTP_PASSWORD
        if not host or not user or not password:
            raise ValueError("Email-to-SMS requires smtp_host, smtp_username, and smtp_password.")

        sent: list[str] = []
        errors: list[str] = []
        ctx = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=15, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
        try:
            server.login(user, password)
            for addr in recipients:
                try:
                    msg = EmailMessage()
                    msg["From"] = user
                    msg["To"] = addr
                    msg["Subject"] = subject
                    msg.set_content(body)
                    server.send_message(msg)
                    sent.append(addr)
                except Exception as exc:
                    errors.append(f"{addr}: {exc}")
        finally:
            try:
                server.quit()
            except Exception:
                pass
        return {"sent": sent, "errors": errors}

    async def _send_via_webhook(self, recipients: list[str], body: str, outcome: dict[str, Any]) -> dict[str, Any]:
        url = _cfg.SMS_WEBHOOK_URL.strip()
        if not url:
            raise ValueError("Webhook provider requires webhook_url.")
        headers = {"Content-Type": "application/json"}
        if _cfg.SMS_WEBHOOK_TOKEN.strip():
            headers["Authorization"] = f"Bearer {_cfg.SMS_WEBHOOK_TOKEN.strip()}"
        payload = {
            "event": "dry_soil_alert",
            "site_name": _cfg.SITE_NAME,
            "recipients": recipients,
            "message": body,
            "sensor": {
                "device_id": outcome.get("device_id"),
                "friendly_name": outcome.get("friendly_name"),
                "zone": outcome.get("zone"),
                "chip": outcome.get("chip"),
            },
            "reading": {
                "ts": outcome.get("ts"),
                "moisture_pct": outcome.get("moisture_pct"),
                "dry_alert_pct": outcome.get("dry_alert_pct"),
                "voltage": outcome.get("voltage"),
                "level": outcome.get("level"),
                "rssi_dbm": outcome.get("rssi_dbm"),
            },
        }
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload, headers=headers) as resp:
                if 200 <= resp.status < 300:
                    return {"sent": recipients, "errors": []}
                txt = await resp.text()
                return {"sent": [], "errors": [f"Webhook HTTP {resp.status}: {txt[:160]}"]}

    async def dispatch_message(
        self,
        outcome: dict[str, Any],
        *,
        is_test: bool = False,
        recipients_override: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        recipients = (
            [str(r).strip() for r in recipients_override if str(r).strip()]
            if recipients_override is not None
            else list(_cfg.SMS_RECIPIENTS)
        )
        if not recipients:
            raise ValueError("No recipient phone numbers configured in [sms_alerts] recipients.")

        body = format_dry_alert_message(outcome, is_test=is_test)
        provider = _cfg.SMS_PROVIDER
        if provider == "twilio":
            result = await self._send_via_twilio(recipients, body)
        elif provider == "email_sms":
            subj = f"DRY SOIL: {outcome.get('zone', 'Garden')} - {outcome.get('friendly_name', outcome.get('device_id'))}"
            result = await asyncio.to_thread(self._send_via_email_sms_sync, recipients, subj, body)
        elif provider == "webhook":
            result = await self._send_via_webhook(recipients, body, outcome)
        else:
            raise ValueError(f"Unsupported SMS provider: {provider}")

        sent_cnt = len(result.get("sent") or [])
        err_list = result.get("errors") or []
        now_ts = int(time.time())
        if sent_cnt > 0:
            self.alerts_sent_count += sent_cnt
            self.last_alert_ts = now_ts
            self.last_alert_summary = f"Sent to {sent_cnt}/{len(recipients)} via {provider} ({outcome.get('device_id')})"
        if err_list:
            self.last_error = "; ".join(err_list)[:240]
            self.coordinator.set_connected(self.provider, sent_cnt > 0, self.last_error)
        else:
            self.last_error = None
            self.coordinator.set_connected(self.provider, True)

        return {
            "status": "ok" if sent_cnt > 0 and not err_list else ("partial" if sent_cnt > 0 else "error"),
            "provider": provider,
            "sent": result.get("sent") or [],
            "errors": err_list,
            "preview_message": body,
        }

    async def run(self) -> None:
        if not _cfg.SMS_ENABLED:
            self.coordinator.set_connected(self.provider, True, "Standby (SMS alerts disabled)")
        else:
            self.coordinator.set_connected(self.provider, True)

        while True:
            try:
                outcome = await self._queue.get()
                if not _cfg.SMS_ENABLED:
                    continue
                res = await self.dispatch_message(outcome, is_test=False)
                logging.info(
                    "SMS_ALERT_DISPATCHED device=%s status=%s sent=%d errors=%d",
                    outcome.get("device_id"),
                    res.get("status"),
                    len(res.get("sent") or []),
                    len(res.get("errors") or []),
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)[:240]
                self.coordinator.set_connected(self.provider, False, self.last_error)
                logging.warning("SMS_ALERT_ERROR detail=%s", exc)
                await asyncio.sleep(2.0)
