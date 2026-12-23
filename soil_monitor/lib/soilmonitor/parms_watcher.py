"""Background parms.ini change watcher and secret-redacting INI editor helpers.

Directly adapted from multiStreamRSI's lib/multistream/parms_watcher.py pattern:
- Masks password/token/secret INI keys with <REDACTED> when sending to the UI.
- Preserves existing disk secrets cleanly if <REDACTED> is left untouched on save.
- Validates INI syntax & numeric bounds before atomic write.
- Computes SHA-256 against STARTUP_PARMS_SHA256 so the UI shows In Sync / Restart Required.
"""

from __future__ import annotations

import asyncio
import configparser
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from lib.soilmonitor import config as _cfg

REDACTED_SENTINEL = "<REDACTED>"
MAX_PARMS_BYTES = 262144
_IO_LOCK = threading.Lock()
_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$")
_SECRET_SUBSTRINGS = ("password", "passwd", "secret", "token", "api_key", "apikey", "private_key")


class ParmsValidationError(ValueError):
    def __init__(self, errors: list[dict], message: Optional[str] = None):
        self.errors = list(errors or [])
        if message is None and self.errors:
            e0 = self.errors[0]
            loc = f"Line {e0.get('line')} " if e0.get("line") else ""
            message = f"{loc}[{e0.get('section', 'parms')}] {e0.get('key', '')}: {e0.get('reason', 'Invalid value')}".strip()
        super().__init__(message or "Invalid parms.ini configuration.")


def _is_secret_key(section_l: str, key_l: str) -> bool:
    return any(tok in key_l for tok in _SECRET_SUBSTRINGS)


def _split_value_and_comment(val_part: str) -> tuple[str, str, str]:
    in_q: Optional[str] = None
    comment_idx: Optional[int] = None
    for idx, ch in enumerate(val_part):
        if ch in ('"', "'"):
            if in_q is None:
                in_q = ch
            elif in_q == ch:
                in_q = None
        elif in_q is None and ch in (";", "#"):
            comment_idx = idx
            break
    before = val_part[:comment_idx] if comment_idx is not None else val_part
    comment = val_part[comment_idx:] if comment_idx is not None else ""
    trimmed = before.rstrip()
    ws_after = before[len(trimmed):]
    lead_len = len(trimmed) - len(trimmed.lstrip())
    return trimmed[:lead_len], trimmed[lead_len:], ws_after + comment


def redact_parms_ini_text(raw_text: str) -> tuple[str, list[dict], int]:
    """Return (redacted_text, sections_index, redacted_count)."""
    lines = raw_text.splitlines(keepends=True)
    out_lines: list[str] = []
    sections: list[dict] = []
    seen: set[str] = set()
    cur_sec = ""
    redacted = 0

    for line_no, line in enumerate(lines, start=1):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: -len(nl)] if nl else line
        stripped = body.strip()
        m = _SECTION_RE.match(body)
        if m:
            sec_raw = m.group(1).strip()
            cur_sec = sec_raw.lower()
            if cur_sec not in seen:
                seen.add(cur_sec)
                sections.append({"name": sec_raw, "line": line_no})
            out_lines.append(line)
            continue
        if not stripped or stripped[0] in (";", "#") or "=" not in body:
            out_lines.append(line)
            continue
        key_part, val_part = body.split("=", 1)
        key_l = key_part.strip().lower()
        if _is_secret_key(cur_sec, key_l):
            lws, val_core, trailing = _split_value_and_comment(val_part)
            if val_core.strip():
                redacted += 1
                out_lines.append(f"{key_part}={lws}{REDACTED_SENTINEL}{trailing}{nl}")
            else:
                out_lines.append(line)
        else:
            out_lines.append(line)

    return "".join(out_lines), sections, redacted


def merge_redacted_parms_ini_text(edited_text: str, existing_raw_text: str) -> str:
    """Restore untouched <REDACTED> placeholders from existing_raw_text."""
    existing_secrets: dict[tuple[str, str], str] = {}
    cur_sec = ""
    for line in existing_raw_text.splitlines():
        body = line.rstrip("\r\n")
        m = _SECTION_RE.match(body)
        if m:
            cur_sec = m.group(1).strip().lower()
            continue
        if "=" not in body or body.strip().startswith((";", "#")):
            continue
        k, v = body.split("=", 1)
        kl = k.strip().lower()
        if _is_secret_key(cur_sec, kl):
            _lws, core, _tr = _split_value_and_comment(v)
            if core.strip():
                existing_secrets[(cur_sec, kl)] = core

    out_lines: list[str] = []
    cur_sec = ""
    for line_no, line in enumerate(edited_text.splitlines(keepends=True), start=1):
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: -len(nl)] if nl else line
        m = _SECTION_RE.match(body)
        if m:
            cur_sec = m.group(1).strip().lower()
            out_lines.append(line)
            continue
        if "=" not in body or body.strip().startswith((";", "#")):
            out_lines.append(line)
            continue
        k, v = body.split("=", 1)
        kl = k.strip().lower()
        if not _is_secret_key(cur_sec, kl):
            out_lines.append(line)
            continue
        lws, core, trailing = _split_value_and_comment(v)
        if core.strip() in (REDACTED_SENTINEL, f'"{REDACTED_SENTINEL}"', f"'{REDACTED_SENTINEL}'"):
            orig = existing_secrets.get((cur_sec, kl))
            if not orig:
                raise ParmsValidationError([
                    {"line": line_no, "section": cur_sec, "key": k.strip(), "reason": "No prior secret exists on disk for <REDACTED>."}
                ])
            out_lines.append(f"{k}={lws}{orig}{trailing}{nl}")
        else:
            out_lines.append(line)
    return "".join(out_lines)


def validate_parms_text(text: str) -> None:
    if len(text.encode("utf-8")) > MAX_PARMS_BYTES:
        raise ParmsValidationError([{"line": 1, "section": "parms.ini", "key": "", "reason": "File exceeds 256 KB limit."}])
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise ParmsValidationError([{"line": getattr(exc, "lineno", 1), "section": "ini", "key": "", "reason": str(exc)}]) from exc

    errors: list[dict] = []
    if parser.has_option("mqtt", "port"):
        raw_port = _split_value_and_comment(parser.get("mqtt", "port"))[1]
        try:
            p = int(raw_port)
            if not (1 <= p <= 65535):
                raise ValueError
        except ValueError:
            errors.append({"section": "mqtt", "key": "port", "reason": "MQTT port must be between 1 and 65535."})

    if parser.has_option("dashboard", "port"):
        raw_dp = _split_value_and_comment(parser.get("dashboard", "port"))[1]
        try:
            p = int(raw_dp)
            if not (1 <= p <= 65535):
                raise ValueError
        except ValueError:
            errors.append({"section": "dashboard", "key": "port", "reason": "Dashboard port must be between 1 and 65535."})

    if parser.has_option("sms_alerts", "send_window"):
        raw_win = _split_value_and_comment(parser.get("sms_alerts", "send_window"))[1]
        if raw_win.strip():
            try:
                _cfg.normalize_send_window(raw_win)
            except ValueError as exc:
                errors.append({"section": "sms_alerts", "key": "send_window", "reason": str(exc)})

    if parser.has_option("sms_alerts", "alert_log_retention_days"):
        raw_ret = _split_value_and_comment(parser.get("sms_alerts", "alert_log_retention_days"))[1]
        try:
            r_days = int(float(raw_ret))
            if not (1 <= r_days <= 3650):
                raise ValueError
        except ValueError:
            errors.append({"section": "sms_alerts", "key": "alert_log_retention_days", "reason": "Retention days must be between 1 and 3650."})

    if parser.has_option("ha_update", "ha_ssh_port"):
        raw_ssh_p = _split_value_and_comment(parser.get("ha_update", "ha_ssh_port"))[1]
        if raw_ssh_p.strip():
            try:
                ssh_p = int(raw_ssh_p)
                if not (1 <= ssh_p <= 65535):
                    raise ValueError
            except ValueError:
                errors.append({"section": "ha_update", "key": "ha_ssh_port", "reason": "HA SSH port must be between 1 and 65535."})

    if parser.has_option("remote_build", "port"):
        raw_rb_p = _split_value_and_comment(parser.get("remote_build", "port"))[1]
        if raw_rb_p.strip():
            try:
                rb_p = int(raw_rb_p)
                if not (1 <= rb_p <= 65535):
                    raise ValueError
            except ValueError:
                errors.append({"section": "remote_build", "key": "port", "reason": "Remote build SSH port must be between 1 and 65535."})

    if errors:
        raise ParmsValidationError(errors)


def read_redacted_parms_ini() -> dict:
    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        raw_text = path.read_text(encoding="utf-8-sig")
        sha = _cfg.compute_file_sha256(path)
    redacted_text, sections, redacted_count = redact_parms_ini_text(raw_text)
    return {
        "path": str(path),
        "content": redacted_text,
        "sections": sections,
        "redacted_count": redacted_count,
        "sha256": sha,
        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
        "restart_required": bool(sha and _cfg.STARTUP_PARMS_SHA256 and sha != _cfg.STARTUP_PARMS_SHA256),
    }


def save_parms_ini_with_secret_preservation(edited_text: str) -> dict:
    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        existing_raw = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        merged = merge_redacted_parms_ini_text(edited_text, existing_raw)
        validate_parms_text(merged)
        fd, tmp_name = tempfile.mkstemp(prefix=".parms.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(merged)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        sha = _cfg.compute_file_sha256(path)
    return {
        "status": "ok",
        "path": str(path),
        "sha256": sha,
        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
        "restart_required": bool(sha and _cfg.STARTUP_PARMS_SHA256 and sha != _cfg.STARTUP_PARMS_SHA256),
    }


def _upsert_ini_section(raw_text: str, section_name: str, kv_updates: dict[str, str]) -> str:
    """Update keys inside [section_name] while preserving all comments and other sections."""
    lines = raw_text.splitlines(keepends=True)
    target_l = section_name.strip().lower()
    in_target = False
    found_section = False
    updated_keys: set[str] = set()
    out_lines: list[str] = []

    def _append_missing(buf: list[str]) -> None:
        for k, v in kv_updates.items():
            if k.lower() not in updated_keys:
                buf.append(f"{k} = {v}\n")
                updated_keys.add(k.lower())

    for line in lines:
        nl = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        body = line[: -len(nl)] if nl else line
        m = _SECTION_RE.match(body)
        if m:
            if in_target:
                _append_missing(out_lines)
            sec_l = m.group(1).strip().lower()
            in_target = sec_l == target_l
            if in_target:
                found_section = True
            out_lines.append(line)
            continue

        if in_target and "=" in body and not body.strip().startswith((";", "#")):
            k_part, val_part = body.split("=", 1)
            kl = k_part.strip().lower()
            if kl in {k.lower(): k for k in kv_updates}:
                canonical = next(k for k in kv_updates if k.lower() == kl)
                lws, _core, trailing = _split_value_and_comment(val_part)
                new_val = kv_updates[canonical]
                out_lines.append(f"{k_part}={lws or ' '}{new_val}{trailing}{nl or chr(10)}")
                updated_keys.add(kl)
                continue
        out_lines.append(line)

    if in_target:
        _append_missing(out_lines)
    elif not found_section:
        if out_lines and not out_lines[-1].endswith("\n"):
            out_lines[-1] += "\n"
        out_lines.append(f"\n[{section_name}]\n")
        _append_missing(out_lines)

    return "".join(out_lines)


def read_sms_alerts_config() -> dict:
    """Return structured [sms_alerts] settings with secrets masked as <REDACTED>."""
    _cfg.ensure_parms_file()
    _cfg.reload_sms_settings()
    return {
        "enabled": bool(_cfg.SMS_ENABLED),
        "provider": _cfg.SMS_PROVIDER,
        "recipients": list(_cfg.SMS_RECIPIENTS),
        "cooldown_hours": float(_cfg.SMS_COOLDOWN_HOURS),
        "hysteresis_pct": float(_cfg.SMS_HYSTERESIS_PCT),
        "battery_alert_enabled": bool(_cfg.SMS_BATTERY_ENABLED),
        "battery_cooldown_hours": float(_cfg.SMS_BATTERY_COOLDOWN_HOURS),
        "battery_hysteresis_pct": float(_cfg.SMS_BATTERY_HYSTERESIS_PCT),
        "send_window": _cfg.SMS_SEND_WINDOW,
        "send_window_timezone": _cfg.SMS_SEND_WINDOW_TZ_NAME,
        "alert_log_retention_days": int(_cfg.SMS_ALERT_LOG_RETENTION_DAYS),
        "twilio_account_sid": _cfg.SMS_TWILIO_ACCOUNT_SID,
        "twilio_auth_token": REDACTED_SENTINEL if _cfg.SMS_TWILIO_AUTH_TOKEN else "",
        "twilio_from_number": _cfg.SMS_TWILIO_FROM_NUMBER,
        "smtp_host": _cfg.SMS_SMTP_HOST,
        "smtp_port": int(_cfg.SMS_SMTP_PORT),
        "smtp_username": _cfg.SMS_SMTP_USERNAME,
        "smtp_password": REDACTED_SENTINEL if _cfg.SMS_SMTP_PASSWORD else "",
        "webhook_url": _cfg.SMS_WEBHOOK_URL,
        "webhook_token": REDACTED_SENTINEL if _cfg.SMS_WEBHOOK_TOKEN else "",
    }


def save_sms_alerts_config(payload: dict) -> dict:
    """Validate & save [sms_alerts] into PARMS_PATH cleanly and hot-reload in memory."""
    raw_recips = payload.get("recipients", [])
    if isinstance(raw_recips, str):
        recips = _cfg._parse_recipients(raw_recips)
    elif isinstance(raw_recips, list):
        recips = _cfg._parse_recipients(",".join(str(x) for x in raw_recips))
    else:
        recips = []

    provider = str(payload.get("provider") or "twilio").strip().lower()
    if provider not in ("twilio", "email_sms", "webhook"):
        raise ValueError("provider must be twilio, email_sms, or webhook")

    cooldown = max(0.25, min(168.0, float(payload.get("cooldown_hours", 12.0))))
    hysteresis = max(0.0, min(30.0, float(payload.get("hysteresis_pct", 5.0))))
    bat_enabled = bool(payload.get("battery_alert_enabled", _cfg.SMS_BATTERY_ENABLED))
    bat_cooldown = max(0.25, min(168.0, float(payload.get("battery_cooldown_hours", _cfg.SMS_BATTERY_COOLDOWN_HOURS))))
    bat_hysteresis = max(0.0, min(30.0, float(payload.get("battery_hysteresis_pct", _cfg.SMS_BATTERY_HYSTERESIS_PCT))))
    send_window_norm, _, _ = _cfg.normalize_send_window(str(payload.get("send_window") or "09:00-19:00"))
    send_window_tz, _ = _cfg.resolve_zoneinfo(str(payload.get("send_window_timezone") or "America/Los_Angeles"))
    retention_days = max(1, min(3650, int(payload.get("alert_log_retention_days", 90))))
    smtp_port = max(1, min(65535, int(payload.get("smtp_port", 587))))

    kv = {
        "enabled": "true" if bool(payload.get("enabled")) else "false",
        "provider": provider,
        "recipients": ", ".join(recips),
        "cooldown_hours": f"{cooldown:g}",
        "hysteresis_pct": f"{hysteresis:g}",
        "battery_alert_enabled": "true" if bat_enabled else "false",
        "battery_cooldown_hours": f"{bat_cooldown:g}",
        "battery_hysteresis_pct": f"{bat_hysteresis:g}",
        "send_window": send_window_norm,
        "send_window_timezone": send_window_tz,
        "alert_log_retention_days": str(retention_days),
        "twilio_account_sid": str(payload.get("twilio_account_sid") or "").strip(),
        "twilio_auth_token": str(payload.get("twilio_auth_token") or "").strip(),
        "twilio_from_number": str(payload.get("twilio_from_number") or "").strip(),
        "smtp_host": str(payload.get("smtp_host") or "smtp.gmail.com").strip(),
        "smtp_port": str(smtp_port),
        "smtp_username": str(payload.get("smtp_username") or "").strip(),
        "smtp_password": str(payload.get("smtp_password") or "").strip(),
        "webhook_url": str(payload.get("webhook_url") or "").strip(),
        "webhook_token": str(payload.get("webhook_token") or "").strip(),
    }

    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        existing_raw = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        updated_text = _upsert_ini_section(existing_raw, "sms_alerts", kv)
        merged = merge_redacted_parms_ini_text(updated_text, existing_raw)
        validate_parms_text(merged)
        fd, tmp_name = tempfile.mkstemp(prefix=".parms.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(merged)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    _cfg.reload_sms_settings()
    return read_sms_alerts_config()


_REMOTE_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_REMOTE_USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_REMOTE_CACHE_RE = re.compile(r"^[A-Za-z0-9_./~-]{1,160}$")


def read_remote_build_config() -> dict:
    """Return structured [remote_build] settings with secrets masked as <REDACTED>."""
    _cfg.ensure_parms_file()
    _cfg.reload_remote_build_settings()
    return {
        "enabled": bool(_cfg.REMOTE_BUILD_ENABLED),
        "host": _cfg.REMOTE_BUILD_HOST,
        "port": int(_cfg.REMOTE_BUILD_PORT),
        "username": _cfg.REMOTE_BUILD_USER,
        "auth_mode": _cfg.REMOTE_BUILD_AUTH_MODE,
        "password": REDACTED_SENTINEL if _cfg.REMOTE_BUILD_PASSWORD else "",
        "ssh_private_key": REDACTED_SENTINEL if _cfg.REMOTE_BUILD_SSH_KEY else "",
        "cache_dir": _cfg.REMOTE_BUILD_CACHE_DIR,
        "clean_remote_secrets": bool(_cfg.REMOTE_BUILD_CLEAN_SECRETS),
    }


def save_remote_build_config(payload: dict) -> dict:
    """Validate & atomically save [remote_build] into PARMS_PATH preserving <REDACTED> secrets."""
    host = str(payload.get("host") or "").strip()
    if host and not _REMOTE_HOST_RE.match(host):
        raise ValueError("Remote host must be a valid hostname or IPv4/IPv6 address (no spaces or special characters).")

    username = str(payload.get("username") or "").strip()
    if username and not _REMOTE_USER_RE.match(username):
        raise ValueError("Remote SSH username may only contain letters, numbers, '.', '_', or '-'.")

    try:
        port = int(payload.get("port", 22))
    except (TypeError, ValueError) as exc:
        raise ValueError("SSH port must be an integer between 1 and 65535.") from exc
    if not (1 <= port <= 65535):
        raise ValueError("SSH port must be between 1 and 65535.")

    auth_mode = str(payload.get("auth_mode") or "password").strip().lower()
    if auth_mode not in ("password", "ssh_key"):
        raise ValueError("auth_mode must be 'password' or 'ssh_key'.")

    cache_dir = str(payload.get("cache_dir") or "~/.cache/soilmonitor-esphome").strip() or "~/.cache/soilmonitor-esphome"
    if not _REMOTE_CACHE_RE.match(cache_dir) or ".." in cache_dir:
        raise ValueError("Remote cache directory must be a safe path without spaces or '..'.")

    raw_pw = str(payload.get("password") or "").strip()
    raw_key = str(payload.get("ssh_private_key") or "").strip()
    if raw_key and raw_key != REDACTED_SENTINEL:
        raw_key = raw_key.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")

    kv = {
        "enabled": "true" if bool(payload.get("enabled")) else "false",
        "host": host,
        "port": str(port),
        "username": username,
        "auth_mode": auth_mode,
        "password": raw_pw,
        "ssh_private_key": raw_key,
        "cache_dir": cache_dir,
        "clean_remote_secrets": "true" if bool(payload.get("clean_remote_secrets", True)) else "false",
    }

    path = _cfg.ensure_parms_file()
    with _IO_LOCK:
        existing_raw = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        updated_text = _upsert_ini_section(existing_raw, "remote_build", kv)
        merged = merge_redacted_parms_ini_text(updated_text, existing_raw)
        validate_parms_text(merged)
        fd, tmp_name = tempfile.mkstemp(prefix=".parms.", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(merged)
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    _cfg.reload_remote_build_settings()
    return read_remote_build_config()



class ParmsWatcher:
    """Async background worker monitoring parms.ini SHA-256 changes against startup."""

    provider = "PARMS_WATCHER"

    def __init__(self, coordinator, poll_interval_seconds: float = 2.0):
        self.coordinator = coordinator
        self.poll_interval = max(1.0, float(poll_interval_seconds))
        self._restarting = False

    def mark_restarting(self, value: bool = True) -> None:
        self._restarting = bool(value)

    async def run(self) -> None:
        self.coordinator.set_connected(self.provider, True)
        while True:
            try:
                path = _cfg.PARMS_PATH
                cur_sha = _cfg.compute_file_sha256(path)
                dirty = bool(
                    cur_sha
                    and _cfg.STARTUP_PARMS_SHA256
                    and cur_sha != _cfg.STARTUP_PARMS_SHA256
                )
                self.coordinator.update_parms_status(
                    {
                        "path": str(path),
                        "startup_sha256": _cfg.STARTUP_PARMS_SHA256,
                        "current_sha256": cur_sha,
                        "restart_required": dirty,
                        "restarting": self._restarting,
                        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                    }
                )
            except Exception as exc:
                logging.warning("PARMS_WATCHER_ERROR detail=%s", exc)
            await asyncio.sleep(self.poll_interval)
