"""Async SMS Dry-Soil Alert Worker supporting Twilio, Email-to-SMS (SMTP), and Webhook."""

from __future__ import annotations

import asyncio
import logging
import re
import smtplib
import socket
import ssl
import time
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Optional

import aiohttp

from lib.soilmonitor import config as _cfg

_EMAIL_ADDR_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class _IPv4SMTP(smtplib.SMTP):
    """SMTP client forcing IPv4 socket connection while keeping hostname for TLS SNI."""

    def _get_socket(self, host: str, port: int, timeout: float):  # type: ignore[override]
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        if not infos:
            return socket.create_connection((host, port), timeout, self.source_address)
        last_exc: Optional[OSError] = None
        for _fam, _type, _proto, _canon, sockaddr in infos:
            try:
                return socket.create_connection(sockaddr, timeout, self.source_address)
            except OSError as exc:
                last_exc = exc
        raise last_exc or OSError(f"No reachable IPv4 address for {host}:{port}")


class _IPv4SMTP_SSL(smtplib.SMTP_SSL):
    """SMTP_SSL client forcing IPv4 socket connection while keeping hostname for TLS SNI."""

    def _get_socket(self, host: str, port: int, timeout: float):  # type: ignore[override]
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        if not infos:
            new_socket = socket.create_connection((host, port), timeout, self.source_address)
        else:
            new_socket = None
            last_exc: Optional[OSError] = None
            for _fam, _type, _proto, _canon, sockaddr in infos:
                try:
                    new_socket = socket.create_connection(sockaddr, timeout, self.source_address)
                    break
                except OSError as exc:
                    last_exc = exc
            if new_socket is None:
                raise last_exc or OSError(f"No reachable IPv4 address for {host}:{port}")
        return self.context.wrap_socket(new_socket, server_hostname=self._host)


def format_dry_alert_message(outcome: dict[str, Any], *, is_test: bool = False) -> str:
    """Format a complete SMS containing location, timestamp, and all sensor readings."""
    site = _cfg.SITE_NAME or "Sensor Monitor"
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


def format_battery_alert_message(outcome: dict[str, Any], *, is_test: bool = False) -> str:
    """Format a complete low-battery SMS containing location, timestamp, and battery readings."""
    site = _cfg.SITE_NAME or "Sensor Monitor"
    dev_id = str(outcome.get("device_id") or "moisture1")
    name = str(outcome.get("friendly_name") or dev_id)
    zone = str(outcome.get("zone") or "Garden")
    chip = str(outcome.get("chip") or "XIAO ESP32-S3")
    ts = int(outcome.get("ts") or time.time())
    local_dt = datetime.fromtimestamp(ts, tz=_cfg.DISPLAY_TZ)
    dt_str = local_dt.strftime("%Y-%m-%d %H:%M:%S %Z")

    bat_pct = outcome.get("battery_pct")
    pct_str = f"{float(bat_pct):.1f}%" if bat_pct is not None else "N/A"
    alert_pct = outcome.get("battery_alert_pct")
    alert_str = f"{float(alert_pct):.1f}%" if alert_pct is not None else "20.0%"
    bat_v = outcome.get("battery_v")
    volt_str = f"{float(bat_v):.2f} V" if bat_v is not None else "--"
    rssi = outcome.get("rssi_dbm")
    rssi_str = f"{int(rssi)} dBm" if rssi is not None else "--"

    prefix = "[TEST ALERT] " if is_test else ""
    return (
        f"{prefix}[{site}] LOW BATTERY ALERT\n"
        f"Location: {zone} - {name} ({dev_id})\n"
        f"Date/Time: {dt_str}\n"
        f"Battery: {pct_str} (Threshold <= {alert_str})\n"
        f"Cell Voltage: {volt_str}\n"
        f"Chip: {chip} | RSSI: {rssi_str}"
    )


class SmsAlerterWorker:
    """Async consumer sending dry-soil and low-battery alerts with cooldown & hysteresis."""

    provider = "SMS_ALERTER"

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self.last_alert_ts: Optional[int] = None
        self.last_alert_summary: Optional[str] = None
        self.last_error: Optional[str] = None
        self.alerts_sent_count = 0

    def is_within_send_window(self, ts: Optional[int] = None) -> bool:
        """Check whether ts falls inside configured send_window (default 09:00-19:00 PST)."""
        try:
            _, start_m, end_m = _cfg.normalize_send_window(_cfg.SMS_SEND_WINDOW)
        except ValueError:
            start_m, end_m = 540, 1140
        if start_m == end_m:
            return True
        now_dt = datetime.fromtimestamp(int(ts or time.time()), tz=_cfg.SMS_SEND_WINDOW_TZ)
        cur_m = now_dt.hour * 60 + now_dt.minute
        if start_m < end_m:
            return start_m <= cur_m < end_m
        return cur_m >= start_m or cur_m < end_m

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "enabled": bool(_cfg.SMS_ENABLED),
            "provider": _cfg.SMS_PROVIDER,
            "recipient_count": len(_cfg.SMS_RECIPIENTS),
            "recipients": list(_cfg.SMS_RECIPIENTS),
            "cooldown_hours": _cfg.SMS_COOLDOWN_HOURS,
            "hysteresis_pct": _cfg.SMS_HYSTERESIS_PCT,
            "battery_alert_enabled": bool(_cfg.SMS_BATTERY_ENABLED),
            "battery_cooldown_hours": _cfg.SMS_BATTERY_COOLDOWN_HOURS,
            "battery_hysteresis_pct": _cfg.SMS_BATTERY_HYSTERESIS_PCT,
            "send_window": _cfg.SMS_SEND_WINDOW,
            "send_window_timezone": _cfg.SMS_SEND_WINDOW_TZ_NAME,
            "alert_log_retention_days": int(_cfg.SMS_ALERT_LOG_RETENTION_DAYS),
            "in_send_window": self.is_within_send_window(),
            "alerts_sent_count": self.alerts_sent_count,
            "last_alert_ts": self.last_alert_ts,
            "last_alert_summary": self.last_alert_summary,
            "last_error": self.last_error,
        }

    async def evaluate_reading(
        self,
        outcome: dict[str, Any],
        *,
        now_ts: Optional[int] = None,
    ) -> None:
        """Check whether an ingested reading crossed into dry territory or recovered."""
        if not outcome.get("registered") or not outcome.get("active", True):
            return
        if str(outcome.get("level") or "").lower() in ("no_sensor", "fault"):
            return
        dev_id = str(outcome.get("device_id") or "")
        pct = outcome.get("moisture_pct")
        if not dev_id or pct is None:
            return

        hysteresis = max(0.0, float(_cfg.SMS_HYSTERESIS_PCT))
        eval_ts = int(now_ts if now_ts is not None else time.time())
        cooldown_s = max(900.0, float(_cfg.SMS_COOLDOWN_HOURS) * 3600.0)
        in_window = self.is_within_send_window(eval_ts)

        decision = await asyncio.to_thread(
            self.coordinator.storage.evaluate_and_update_sms_state,
            dev_id,
            moisture_pct=float(pct),
            hysteresis_pct=hysteresis,
            cooldown_s=cooldown_s,
            eval_ts=eval_ts,
            sms_enabled=bool(_cfg.SMS_ENABLED),
            has_recipients=bool(_cfg.SMS_RECIPIENTS),
            in_send_window=in_window,
        )

        action = decision.get("action")
        if action == "outside_window":
            logging.debug(
                "SMS_OUTSIDE_SEND_WINDOW device=%s window=%s tz=%s",
                dev_id,
                _cfg.SMS_SEND_WINDOW,
                _cfg.SMS_SEND_WINDOW_TZ_NAME,
            )
            return

        if action == "cooldown_active":
            logging.debug(
                "SMS_COOLDOWN_ACTIVE device=%s remaining_s=%s",
                dev_id,
                decision.get("remaining_s"),
            )
            return

        if action == "send":
            logging.info(
                "SMS_ALERT_QUEUED device=%s moisture_pct=%.1f dry_alert_pct=%.1f cooldown_hours=%g",
                dev_id,
                float(pct),
                float(decision.get("dry_alert_pct") or outcome.get("dry_alert_pct") or 28.0),
                float(_cfg.SMS_COOLDOWN_HOURS),
            )
            try:
                queued = dict(outcome)
                queued["alert_type"] = "dry_soil"
                queued["dry_alert_pct"] = float(
                    decision.get("dry_alert_pct") or outcome.get("dry_alert_pct") or 28.0
                )
                self._queue.put_nowait(queued)
            except asyncio.QueueFull:
                logging.warning("SMS_ALERT_QUEUE_FULL dropping alert for %s", dev_id)

    async def evaluate_battery_reading(
        self,
        outcome: dict[str, Any],
        *,
        now_ts: Optional[int] = None,
    ) -> None:
        """Check whether an ingested reading crossed into low-battery territory or recovered."""
        if not outcome.get("registered") or not outcome.get("active", True):
            return
        dev_id = str(outcome.get("device_id") or "")
        bat_pct = outcome.get("battery_pct")
        if not dev_id or bat_pct is None:
            return

        hysteresis = max(0.0, float(_cfg.SMS_BATTERY_HYSTERESIS_PCT))
        eval_ts = int(now_ts if now_ts is not None else time.time())
        cooldown_s = max(900.0, float(_cfg.SMS_BATTERY_COOLDOWN_HOURS) * 3600.0)
        in_window = self.is_within_send_window(eval_ts)

        decision = await asyncio.to_thread(
            self.coordinator.storage.evaluate_and_update_battery_sms_state,
            dev_id,
            battery_pct=float(bat_pct),
            hysteresis_pct=hysteresis,
            cooldown_s=cooldown_s,
            eval_ts=eval_ts,
            sms_enabled=bool(_cfg.SMS_ENABLED),
            battery_alert_enabled=bool(_cfg.SMS_BATTERY_ENABLED),
            has_recipients=bool(_cfg.SMS_RECIPIENTS),
            in_send_window=in_window,
        )

        action = decision.get("action")
        if action == "outside_window":
            logging.debug(
                "BATTERY_SMS_OUTSIDE_SEND_WINDOW device=%s window=%s tz=%s",
                dev_id,
                _cfg.SMS_SEND_WINDOW,
                _cfg.SMS_SEND_WINDOW_TZ_NAME,
            )
            return

        if action == "cooldown_active":
            logging.debug(
                "BATTERY_SMS_COOLDOWN_ACTIVE device=%s remaining_s=%s",
                dev_id,
                decision.get("remaining_s"),
            )
            return

        if action == "send":
            thresh = float(decision.get("battery_alert_pct") or outcome.get("battery_alert_pct") or 20.0)
            logging.info(
                "BATTERY_SMS_ALERT_QUEUED device=%s battery_pct=%.1f battery_alert_pct=%.1f cooldown_hours=%g",
                dev_id,
                float(bat_pct),
                thresh,
                float(_cfg.SMS_BATTERY_COOLDOWN_HOURS),
            )
            try:
                queued = dict(outcome)
                queued["alert_type"] = "low_battery"
                queued["battery_alert_pct"] = thresh
                self._queue.put_nowait(queued)
            except asyncio.QueueFull:
                logging.warning("BATTERY_SMS_ALERT_QUEUE_FULL dropping alert for %s", dev_id)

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

    def _open_smtp_with_fallback(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        ctx: ssl.SSLContext,
    ) -> tuple[smtplib.SMTP, int, str]:
        """Connect, upgrade TLS, and authenticate with IPv4 & Port 465 SSL fallbacks."""
        attempts: list[tuple[int, bool, bool, str]] = [
            (port, port == 465, False, f"{port}/{'SSL' if port == 465 else 'STARTTLS'}"),
            (port, port == 465, True, f"{port}/{'SSL' if port == 465 else 'STARTTLS'}-IPv4"),
        ]
        if port != 465:
            attempts.append((465, True, False, "465/SSL-fallback"))
            attempts.append((465, True, True, "465/SSL-IPv4-fallback"))
        else:
            attempts.append((587, False, True, "587/STARTTLS-IPv4-fallback"))

        failures: list[str] = []
        for try_port, use_ssl, ipv4_only, label in attempts:
            server: Optional[smtplib.SMTP] = None
            stage = "connect"
            try:
                if use_ssl:
                    cls = _IPv4SMTP_SSL if ipv4_only else smtplib.SMTP_SSL
                    server = cls(host, try_port, local_hostname="soilmonitor.local", timeout=15, context=ctx)
                    stage = "ehlo"
                    server.ehlo()
                else:
                    cls = _IPv4SMTP if ipv4_only else smtplib.SMTP
                    server = cls(host, try_port, local_hostname="soilmonitor.local", timeout=15)
                    stage = "ehlo"
                    server.ehlo()
                    stage = "starttls"
                    server.starttls(context=ctx)
                    stage = "ehlo-tls"
                    server.ehlo()

                stage = "login"
                # Authenticate with a single advertised mechanism (PLAIN, or LOGIN if PLAIN absent).
                # Standard smtplib.login() retries AUTH LOGIN after a 535 on AUTH PLAIN, which causes
                # smtp.gmail.com to drop the socket ("Connection unexpectedly closed") and hide 535 BadCredentials.
                advertised = set((server.esmtp_features.get("auth") or "").upper().split())
                server.user, server.password = user, password
                if "PLAIN" in advertised:
                    code, resp = server.auth("PLAIN", server.auth_plain, initial_response_ok=True)
                    if code not in (235, 503):
                        raise smtplib.SMTPAuthenticationError(code, resp)
                elif "LOGIN" in advertised:
                    code, resp = server.auth("LOGIN", server.auth_login, initial_response_ok=True)
                    if code not in (235, 503):
                        raise smtplib.SMTPAuthenticationError(code, resp)
                else:
                    server.login(user, password)

                logging.info("SMTP_CONNECTED host=%s mode=%s", host, label)
                return server, try_port, label
            except smtplib.SMTPAuthenticationError as exc:
                if server is not None:
                    try:
                        server.close()
                    except Exception:
                        pass
                err_txt = exc.smtp_error.decode("utf-8", errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error or exc)
                raise ValueError(
                    f"SMTP login rejected for {user} on {host}:{try_port} ({err_txt[:160]}). "
                    "Re-enter your 16-character Google App Password (myaccount.google.com/apppasswords — not your regular Gmail password)."
                ) from exc
            except Exception as exc:
                if server is not None:
                    try:
                        server.close()
                    except Exception:
                        pass
                failures.append(f"{label}@{stage}: {exc}")
                logging.warning("SMTP_CONNECT_RETRY host=%s mode=%s stage=%s detail=%s", host, label, stage, exc)

        summary = "; ".join(failures[:3])
        raise ConnectionError(
            f"Could not connect to SMTP server {host} ({summary}). "
            "Check outbound ports 587/465 on your firewall/ISP or switch to Twilio / Webhook."
        )

    def _send_via_email_sms_sync(self, recipients: list[str], subject: str, body: str) -> dict[str, Any]:
        host = _cfg.SMS_SMTP_HOST.strip()
        port = int(_cfg.SMS_SMTP_PORT or 587)
        user = _cfg.SMS_SMTP_USERNAME.strip()
        password = _cfg.SMS_SMTP_PASSWORD
        if not host or not user or not password:
            raise ValueError("Email-to-SMS requires smtp_host, smtp_username, and smtp_password.")

        if "gmail" in host.lower() or "googlemail" in host.lower():
            password = password.replace(" ", "")

        valid_recipients: list[str] = []
        errors: list[str] = []
        for addr in recipients:
            clean = str(addr).strip()
            if _EMAIL_ADDR_RE.match(clean):
                valid_recipients.append(clean)
            else:
                errors.append(
                    f"{clean}: Not an Email-to-SMS address — enter a carrier SMS email "
                    "(e.g. 4085551234@vtext.com, 4085551234@txt.att.net, 4085551234@tmomail.net) "
                    "or a normal email address."
                )

        if not valid_recipients:
            return {"sent": [], "errors": errors}

        sent: list[str] = []
        ctx = ssl.create_default_context()
        server, _used_port, _mode = self._open_smtp_with_fallback(host, port, user, password, ctx)
        try:
            for addr in valid_recipients:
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
                try:
                    server.close()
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
        alert_type = str(outcome.get("alert_type") or "dry_soil")
        event_name = "low_battery_alert" if alert_type == "low_battery" else "dry_soil_alert"
        payload = {
            "event": event_name,
            "alert_type": alert_type,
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
                "battery_pct": outcome.get("battery_pct"),
                "battery_alert_pct": outcome.get("battery_alert_pct"),
                "battery_v": outcome.get("battery_v"),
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

        alert_type = "low_battery" if str(outcome.get("alert_type") or "").strip().lower() == "low_battery" else "dry_soil"
        body = (
            format_battery_alert_message(outcome, is_test=is_test)
            if alert_type == "low_battery"
            else format_dry_alert_message(outcome, is_test=is_test)
        )
        provider = _cfg.SMS_PROVIDER
        now_ts = int(time.time())
        log_moisture = None if alert_type == "low_battery" else outcome.get("moisture_pct")
        log_dry_thresh = None if alert_type == "low_battery" else outcome.get("dry_alert_pct")
        log_voltage = None if alert_type == "low_battery" else outcome.get("voltage")
        try:
            if provider == "twilio":
                result = await self._send_via_twilio(recipients, body)
            elif provider == "email_sms":
                prefix = "LOW BATTERY" if alert_type == "low_battery" else "DRY SOIL"
                subj = f"{prefix}: {outcome.get('zone', 'Garden')} - {outcome.get('friendly_name', outcome.get('device_id'))}"
                result = await asyncio.to_thread(self._send_via_email_sms_sync, recipients, subj, body)
            elif provider == "webhook":
                result = await self._send_via_webhook(recipients, body, outcome)
            else:
                raise ValueError(f"Unsupported SMS provider: {provider}")
        except Exception as send_exc:
            err_text = str(send_exc)[:240]
            self.last_error = err_text
            self.coordinator.set_connected(self.provider, False, err_text)
            try:
                await asyncio.to_thread(
                    self.coordinator.storage.insert_alert_log,
                    device_id=str(outcome.get("device_id") or "moisture1"),
                    friendly_name=str(outcome.get("friendly_name") or ""),
                    zone=str(outcome.get("zone") or ""),
                    provider=provider,
                    status="error",
                    is_test=is_test,
                    alert_type=alert_type,
                    moisture_pct=log_moisture,
                    dry_alert_pct=log_dry_thresh,
                    voltage=log_voltage,
                    battery_pct=outcome.get("battery_pct"),
                    battery_alert_pct=outcome.get("battery_alert_pct"),
                    battery_v=outcome.get("battery_v"),
                    recipients=recipients,
                    sent=[],
                    errors=[err_text],
                    message_body=body,
                    ts=now_ts,
                )
            except Exception as log_exc:
                logging.warning("ALERT_LOG_WRITE_ERROR detail=%s", log_exc)
            raise

        sent_list = list(result.get("sent") or [])
        sent_cnt = len(sent_list)
        err_list = list(result.get("errors") or [])
        status_str = "ok" if sent_cnt > 0 and not err_list else ("partial" if sent_cnt > 0 else "error")

        if sent_cnt > 0:
            self.alerts_sent_count += sent_cnt
            self.last_alert_ts = now_ts
            self.last_alert_summary = f"Sent {alert_type} to {sent_cnt}/{len(recipients)} via {provider} ({outcome.get('device_id')})"
        if err_list:
            self.last_error = "; ".join(err_list)[:240]
            self.coordinator.set_connected(self.provider, sent_cnt > 0, self.last_error)
        else:
            self.last_error = None
            self.coordinator.set_connected(self.provider, True)

        try:
            await asyncio.to_thread(
                self.coordinator.storage.insert_alert_log,
                device_id=str(outcome.get("device_id") or "moisture1"),
                friendly_name=str(outcome.get("friendly_name") or ""),
                zone=str(outcome.get("zone") or ""),
                provider=provider,
                status=status_str,
                is_test=is_test,
                alert_type=alert_type,
                moisture_pct=log_moisture,
                dry_alert_pct=log_dry_thresh,
                voltage=log_voltage,
                battery_pct=outcome.get("battery_pct"),
                battery_alert_pct=outcome.get("battery_alert_pct"),
                battery_v=outcome.get("battery_v"),
                recipients=recipients,
                sent=sent_list,
                errors=err_list,
                message_body=body,
                ts=now_ts,
            )
        except Exception as log_exc:
            logging.warning("ALERT_LOG_WRITE_ERROR detail=%s", log_exc)

        return {
            "status": status_str,
            "alert_type": alert_type,
            "provider": provider,
            "sent": sent_list,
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
