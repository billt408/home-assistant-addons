"""Centralized runtime configuration loader for Sensor Monitor HA Add-on.

Loads defaults from lib/parms.ini (or /data/parms.ini inside Home Assistant OS),
applies environment overrides populated by run.sh / bashio, and exposes a live
SHA-256 baseline digest for ParmsWatcher change detection.
"""

from __future__ import annotations

import configparser
import hashlib
import os
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

APP_VERSION = "0.1.103"
APP_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("SOIL_DATA_DIR", str(APP_ROOT / "data"))).expanduser()
PARMS_TEMPLATE_PATH = APP_ROOT / "lib" / "parms.ini"
PARMS_PATH = Path(
    os.getenv("SOIL_PARMS_PATH", str(DATA_DIR / "parms.ini"))
).expanduser()

# Live configuration globals (populated by load_settings())
DISPLAY_TZ_NAME = "America/Los_Angeles"
DISPLAY_TZ = ZoneInfo(DISPLAY_TZ_NAME)
SITE_NAME = "Sensor Monitor"
RETENTION_DAYS = 90
ROLLUP_INTERVAL_SECONDS = 300

MQTT_ENABLED = True
MQTT_HOST = "core-mosquitto"
MQTT_PORT = 1883
MQTT_USER = "mqtt_soil"
MQTT_PASSWORD = ""
MQTT_TOPIC_PREFIX = "tumi"
MQTT_CLIENT_ID = "ha_soil_monitor"
MQTT_RECONNECT_MAX_SECONDS = 30

DB_PATH = str(DATA_DIR / "soil_monitor.db")
WAL_MODE = True
BATCH_FLUSH_SECONDS = 1.0

ANALYTICS_ENABLED = True
ANALYTICS_MAX_WORKERS = 2
IRRIGATION_JUMP_PCT = 12.0
SLOPE_LOOKBACK_HOURS = 12

WATCHDOG_ENABLED = True
WATCHDOG_CHECK_SECONDS = 60
STALE_MULTIPLIER = 2.5
STALE_GRACE_SECONDS = 180

DASHBOARD_HOST = "0.0.0.0"
DASHBOARD_PORT = 7124
DASHBOARD_POLL_SECONDS = 5

SMS_ENABLED = False
SMS_PROVIDER = "twilio"
SMS_RECIPIENTS: list[str] = []
SMS_COOLDOWN_HOURS = 12.0
SMS_HYSTERESIS_PCT = 5.0
SMS_BATTERY_ENABLED = True
SMS_BATTERY_COOLDOWN_HOURS = 12.0
SMS_BATTERY_HYSTERESIS_PCT = 5.0
SMS_SEND_WINDOW = "09:00-19:00"
SMS_SEND_WINDOW_TZ_NAME = "America/Los_Angeles"
SMS_SEND_WINDOW_TZ = ZoneInfo(SMS_SEND_WINDOW_TZ_NAME)
SMS_ALERT_LOG_RETENTION_DAYS = 90
SMS_TWILIO_ACCOUNT_SID = ""
SMS_TWILIO_AUTH_TOKEN = ""
SMS_TWILIO_FROM_NUMBER = ""
SMS_SMTP_HOST = "smtp.gmail.com"
SMS_SMTP_PORT = 587
SMS_SMTP_USERNAME = ""
SMS_SMTP_PASSWORD = ""
SMS_WEBHOOK_URL = ""
SMS_WEBHOOK_TOKEN = ""

REMOTE_BUILD_ENABLED = False
REMOTE_BUILD_HOST = ""
REMOTE_BUILD_PORT = 22
REMOTE_BUILD_USER = ""
REMOTE_BUILD_AUTH_MODE = "password"
REMOTE_BUILD_PASSWORD = ""
REMOTE_BUILD_SSH_KEY = ""
REMOTE_BUILD_CACHE_DIR = "~/.cache/soilmonitor-esphome"
REMOTE_BUILD_CLEAN_SECRETS = True

STARTUP_PARMS_SHA256 = ""

_TZ_ALIASES = {
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "UTC": "UTC",
}


def resolve_zoneinfo(raw_tz: str) -> tuple[str, ZoneInfo]:
    clean = str(raw_tz or "").strip() or "America/Los_Angeles"
    mapped = _TZ_ALIASES.get(clean.upper(), clean)
    try:
        return mapped, ZoneInfo(mapped)
    except Exception:
        return "UTC", ZoneInfo("UTC")


def _parse_template_sections(tpl_text: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """Parse template INI into [(section_lower, header_line, [(key_lower, raw_line), ...])]."""
    sections: list[tuple[str, str, list[tuple[str, str]]]] = []
    cur_l = ""
    cur_hdr = ""
    cur_items: list[tuple[str, str]] = []
    for line in tpl_text.splitlines(keepends=True):
        st = line.strip()
        if st.startswith("[") and "]" in st:
            if cur_l:
                sections.append((cur_l, cur_hdr, cur_items))
            sec_raw = st[1 : st.index("]")].strip()
            cur_l = sec_raw.lower()
            cur_hdr = line if line.endswith("\n") else line + "\n"
            cur_items = []
            continue
        if cur_l and "=" in line and st and st[0] not in (";", "#"):
            k = line.split("=", 1)[0].strip().lower()
            if k:
                raw_ln = line if line.endswith("\n") else line + "\n"
                cur_items.append((k, raw_ln))
    if cur_l:
        sections.append((cur_l, cur_hdr, cur_items))
    return sections


def _merge_parms_with_template(cur_text: str, tpl_text: str) -> str:
    """Append missing sections and keys from tpl_text while preserving every existing value & secret."""
    tpl_sections = _parse_template_sections(tpl_text)
    if not tpl_sections:
        return cur_text

    # Index existing sections and keys per section
    existing_keys: dict[str, set[str]] = {}
    cur_sec = ""
    lines = cur_text.splitlines(keepends=True)
    for line in lines:
        st = line.strip()
        if st.startswith("[") and "]" in st:
            cur_sec = st[1 : st.index("]")].strip().lower()
            existing_keys.setdefault(cur_sec, set())
            continue
        if cur_sec and "=" in line and st and st[0] not in (";", "#"):
            k = line.split("=", 1)[0].strip().lower()
            if k:
                existing_keys[cur_sec].add(k)

    tpl_by_sec = {sec_l: items for sec_l, _hdr, items in tpl_sections}
    out_lines: list[str] = []
    cur_sec = ""
    changed = False

    def _flush_missing(sec_l: str) -> None:
        nonlocal changed
        if not sec_l or sec_l not in tpl_by_sec:
            return
        have = existing_keys.get(sec_l, set())
        missing = [raw_ln for k_l, raw_ln in tpl_by_sec[sec_l] if k_l not in have]
        if missing:
            # Insert before trailing blank lines of the section
            trailing_blanks: list[str] = []
            while out_lines and not out_lines[-1].strip():
                trailing_blanks.append(out_lines.pop())
            if out_lines and not out_lines[-1].endswith("\n"):
                out_lines[-1] += "\n"
            out_lines.extend(missing)
            existing_keys.setdefault(sec_l, set()).update(
                k_l for k_l, _ln in tpl_by_sec[sec_l]
            )
            while trailing_blanks:
                out_lines.append(trailing_blanks.pop())
            changed = True

    for line in lines:
        st = line.strip()
        if st.startswith("[") and "]" in st:
            _flush_missing(cur_sec)
            cur_sec = st[1 : st.index("]")].strip().lower()
        elif (
            cur_sec == "general"
            and "=" in line
            and st
            and st[0] not in (";", "#")
        ):
            k_part, v_part = line.split("=", 1)
            if k_part.strip().lower() == "site_name" and _strip_comment(v_part) == "Yard Soil Monitor":
                line = line.replace("Yard Soil Monitor", "Sensor Monitor", 1)
                changed = True
        out_lines.append(line)
    _flush_missing(cur_sec)

    # Append brand-new sections from template
    for sec_l, hdr_ln, items in tpl_sections:
        if sec_l not in existing_keys:
            if out_lines and not out_lines[-1].endswith("\n"):
                out_lines[-1] += "\n"
            if out_lines and out_lines[-1].strip():
                out_lines.append("\n")
            out_lines.append(hdr_ln)
            for _k_l, raw_ln in items:
                out_lines.append(raw_ln)
            changed = True

    return "".join(out_lines) if changed else cur_text


def ensure_parms_file() -> Path:
    """Ensure persistent PARMS_PATH exists, non-destructively merging new template keys/sections."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PARMS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not PARMS_PATH.exists() and PARMS_TEMPLATE_PATH.exists():
        shutil.copy2(PARMS_TEMPLATE_PATH, PARMS_PATH)
    elif not PARMS_PATH.exists():
        PARMS_PATH.write_text("[general]\nsite_name = Sensor Monitor\n", encoding="utf-8")
    elif PARMS_TEMPLATE_PATH.exists():
        try:
            cur_text = PARMS_PATH.read_text(encoding="utf-8-sig")
            tpl_text = PARMS_TEMPLATE_PATH.read_text(encoding="utf-8-sig")
            merged = _merge_parms_with_template(cur_text, tpl_text)
            if merged != cur_text:
                PARMS_PATH.write_text(merged, encoding="utf-8")
        except OSError:
            pass
    return PARMS_PATH


def compute_file_sha256(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _strip_comment(raw: str) -> str:
    val = str(raw or "").strip()
    in_q = None
    for idx, ch in enumerate(val):
        if ch in ('"', "'"):
            if in_q is None:
                in_q = ch
            elif in_q == ch:
                in_q = None
        elif in_q is None and ch in (";", "#"):
            return val[:idx].strip()
    return val.strip().strip('"').strip("'")


def _as_bool(raw: str, default: bool) -> bool:
    clean = _strip_comment(raw).lower()
    if clean in ("true", "1", "yes", "on"):
        return True
    if clean in ("false", "0", "no", "off"):
        return False
    return default


def _as_int(raw: str, default: int, min_v: int, max_v: int) -> int:
    try:
        val = int(float(_strip_comment(raw)))
        return max(min_v, min(max_v, val))
    except (TypeError, ValueError):
        return default


def _as_float(raw: str, default: float, min_v: float, max_v: float) -> float:
    try:
        val = float(_strip_comment(raw))
        return max(min_v, min(max_v, val))
    except (TypeError, ValueError):
        return default


def load_settings(ini_override: str | None = None) -> Path:
    """Load INI + HA bashio env overrides and record STARTUP_PARMS_SHA256."""
    global PARMS_PATH, DISPLAY_TZ_NAME, DISPLAY_TZ, SITE_NAME, RETENTION_DAYS, ROLLUP_INTERVAL_SECONDS
    global MQTT_ENABLED, MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD, MQTT_TOPIC_PREFIX
    global MQTT_CLIENT_ID, MQTT_RECONNECT_MAX_SECONDS
    global DB_PATH, WAL_MODE, BATCH_FLUSH_SECONDS
    global ANALYTICS_ENABLED, ANALYTICS_MAX_WORKERS, IRRIGATION_JUMP_PCT, SLOPE_LOOKBACK_HOURS
    global WATCHDOG_ENABLED, WATCHDOG_CHECK_SECONDS, STALE_MULTIPLIER, STALE_GRACE_SECONDS
    global DASHBOARD_HOST, DASHBOARD_PORT, DASHBOARD_POLL_SECONDS, STARTUP_PARMS_SHA256

    if ini_override:
        PARMS_PATH = Path(ini_override).expanduser()

    path = ensure_parms_file()
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(path, encoding="utf-8-sig")

    def _get(sec: str, key: str, fallback: str = "") -> str:
        if parser.has_option(sec, key):
            return _strip_comment(parser.get(sec, key, fallback=fallback))
        return fallback

    tz_raw = os.getenv("SOIL_TIMEZONE") or _get("general", "timezone", DISPLAY_TZ_NAME)
    DISPLAY_TZ_NAME, DISPLAY_TZ = resolve_zoneinfo(tz_raw)
    SITE_NAME = os.getenv("SOIL_SITE_NAME") or _get("general", "site_name", SITE_NAME)
    RETENTION_DAYS = _as_int(
        os.getenv("SOIL_RETENTION_DAYS") or _get("general", "retention_days", str(RETENTION_DAYS)),
        90,
        7,
        3650,
    )
    ROLLUP_INTERVAL_SECONDS = _as_int(
        _get("general", "rollup_interval_seconds", str(ROLLUP_INTERVAL_SECONDS)),
        300,
        30,
        3600,
    )

    MQTT_ENABLED = _as_bool(_get("mqtt", "enabled", "true"), True)
    MQTT_HOST = os.getenv("SOIL_MQTT_HOST") or _get("mqtt", "host", MQTT_HOST)
    MQTT_PORT = _as_int(
        os.getenv("SOIL_MQTT_PORT") or _get("mqtt", "port", str(MQTT_PORT)),
        1883,
        1,
        65535,
    )
    MQTT_USER = os.getenv("SOIL_MQTT_USER") or _get("mqtt", "username", MQTT_USER)
    MQTT_PASSWORD = os.getenv("SOIL_MQTT_PASSWORD") or _get("mqtt", "password", "")
    MQTT_TOPIC_PREFIX = (
        os.getenv("SOIL_MQTT_TOPIC_PREFIX") or _get("mqtt", "topic_prefix", MQTT_TOPIC_PREFIX)
    ).strip("/") or "tumi"
    MQTT_CLIENT_ID = _get("mqtt", "client_id", MQTT_CLIENT_ID) or "ha_soil_monitor"
    MQTT_RECONNECT_MAX_SECONDS = _as_int(_get("mqtt", "reconnect_max_seconds", "30"), 30, 5, 300)

    default_db = str(DATA_DIR / "soil_monitor.db")
    DB_PATH = os.getenv("SOIL_DB_PATH") or _get("storage", "db_path", default_db)
    WAL_MODE = _as_bool(_get("storage", "wal_mode", "true"), True)
    BATCH_FLUSH_SECONDS = _as_float(_get("storage", "batch_flush_seconds", "1.0"), 1.0, 0.2, 30.0)

    ANALYTICS_ENABLED = _as_bool(_get("analytics", "enabled", "true"), True)
    ANALYTICS_MAX_WORKERS = _as_int(_get("analytics", "max_workers", "2"), 2, 1, 4)
    IRRIGATION_JUMP_PCT = _as_float(_get("analytics", "irrigation_jump_pct", "12.0"), 12.0, 3.0, 60.0)
    SLOPE_LOOKBACK_HOURS = _as_int(_get("analytics", "slope_lookback_hours", "12"), 12, 2, 72)

    WATCHDOG_ENABLED = _as_bool(_get("watchdog", "enabled", "true"), True)
    WATCHDOG_CHECK_SECONDS = _as_int(_get("watchdog", "check_interval_seconds", "60"), 60, 10, 600)
    STALE_MULTIPLIER = _as_float(_get("watchdog", "stale_multiplier", "2.5"), 2.5, 1.2, 12.0)
    STALE_GRACE_SECONDS = _as_int(_get("watchdog", "stale_grace_seconds", "180"), 180, 30, 3600)

    DASHBOARD_HOST = os.getenv("SOIL_DASHBOARD_HOST") or _get("dashboard", "host", "0.0.0.0")
    DASHBOARD_PORT = _as_int(
        os.getenv("PORT") or os.getenv("SOIL_DASHBOARD_PORT") or _get("dashboard", "port", "7124"),
        7124,
        1,
        65535,
    )
    DASHBOARD_POLL_SECONDS = _as_int(_get("dashboard", "poll_seconds", "5"), 5, 2, 60)

    _apply_sms_from_parser(parser)
    _apply_remote_build_from_parser(parser)

    STARTUP_PARMS_SHA256 = compute_file_sha256(path)
    return path


def _parse_recipients(raw: str) -> list[str]:
    items = []
    seen: set[str] = set()
    for part in str(raw or "").replace(";", ",").replace("\n", ",").split(","):
        val = part.strip()
        if val and val not in seen:
            seen.add(val)
            items.append(val)
    return items


def _parse_hhmm_token(tok: str) -> int:
    clean = str(tok or "").strip().lower().replace(" ", "")
    ampm = None
    if clean.endswith("am") or clean.endswith("pm"):
        ampm = clean[-2:]
        clean = clean[:-2]
    if ":" in clean:
        h_s, m_s = clean.split(":", 1)
        h, m = int(h_s), int(m_s)
    else:
        h, m = int(clean), 0
    if ampm == "am":
        if h == 12:
            h = 0
    elif ampm == "pm":
        if h < 12:
            h += 12
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Invalid time value: {tok}")
    return h * 60 + m


def normalize_send_window(raw: str) -> tuple[str, int, int]:
    """Parse '09:00-19:00' or '9am-7pm' into ('HH:MM-HH:MM', start_min, end_min)."""
    txt = str(raw or "").strip() or "09:00-19:00"
    if "-" not in txt:
        raise ValueError("send_window must be formatted as HH:MM-HH:MM (e.g. 09:00-19:00)")
    left, right = txt.split("-", 1)
    start_m = _parse_hhmm_token(left)
    end_m = _parse_hhmm_token(right)
    norm = f"{start_m // 60:02d}:{start_m % 60:02d}-{end_m // 60:02d}:{end_m % 60:02d}"
    return norm, start_m, end_m


def _apply_sms_from_parser(parser: configparser.ConfigParser) -> None:
    global SMS_ENABLED, SMS_PROVIDER, SMS_RECIPIENTS, SMS_COOLDOWN_HOURS, SMS_HYSTERESIS_PCT
    global SMS_BATTERY_ENABLED, SMS_BATTERY_COOLDOWN_HOURS, SMS_BATTERY_HYSTERESIS_PCT
    global SMS_SEND_WINDOW, SMS_SEND_WINDOW_TZ_NAME, SMS_SEND_WINDOW_TZ, SMS_ALERT_LOG_RETENTION_DAYS
    global SMS_TWILIO_ACCOUNT_SID, SMS_TWILIO_AUTH_TOKEN, SMS_TWILIO_FROM_NUMBER
    global SMS_SMTP_HOST, SMS_SMTP_PORT, SMS_SMTP_USERNAME, SMS_SMTP_PASSWORD
    global SMS_WEBHOOK_URL, SMS_WEBHOOK_TOKEN

    def _sget(key: str, fallback: str = "") -> str:
        if parser.has_option("sms_alerts", key):
            return _strip_comment(parser.get("sms_alerts", key, fallback=fallback))
        return fallback

    SMS_ENABLED = _as_bool(_sget("enabled", "false"), False)
    prov = _sget("provider", "twilio").strip().lower()
    SMS_PROVIDER = prov if prov in ("twilio", "email_sms", "webhook") else "twilio"
    SMS_RECIPIENTS = _parse_recipients(_sget("recipients", ""))
    SMS_COOLDOWN_HOURS = _as_float(_sget("cooldown_hours", "12.0"), 12.0, 0.25, 168.0)
    SMS_HYSTERESIS_PCT = _as_float(_sget("hysteresis_pct", "5.0"), 5.0, 0.0, 30.0)
    SMS_BATTERY_ENABLED = _as_bool(_sget("battery_alert_enabled", "true"), True)
    SMS_BATTERY_COOLDOWN_HOURS = _as_float(
        _sget("battery_cooldown_hours", str(SMS_COOLDOWN_HOURS)),
        SMS_COOLDOWN_HOURS,
        0.25,
        168.0,
    )
    SMS_BATTERY_HYSTERESIS_PCT = _as_float(_sget("battery_hysteresis_pct", "5.0"), 5.0, 0.0, 30.0)
    try:
        SMS_SEND_WINDOW, _, _ = normalize_send_window(_sget("send_window", "09:00-19:00"))
    except ValueError:
        SMS_SEND_WINDOW = "09:00-19:00"
    SMS_SEND_WINDOW_TZ_NAME, SMS_SEND_WINDOW_TZ = resolve_zoneinfo(
        _sget("send_window_timezone", "America/Los_Angeles")
    )
    SMS_ALERT_LOG_RETENTION_DAYS = _as_int(_sget("alert_log_retention_days", "90"), 90, 1, 3650)
    SMS_TWILIO_ACCOUNT_SID = _sget("twilio_account_sid", "")
    SMS_TWILIO_AUTH_TOKEN = _sget("twilio_auth_token", "")
    SMS_TWILIO_FROM_NUMBER = _sget("twilio_from_number", "")
    SMS_SMTP_HOST = _sget("smtp_host", "smtp.gmail.com") or "smtp.gmail.com"
    SMS_SMTP_PORT = _as_int(_sget("smtp_port", "587"), 587, 1, 65535)
    SMS_SMTP_USERNAME = _sget("smtp_username", "")
    SMS_SMTP_PASSWORD = _sget("smtp_password", "")
    SMS_WEBHOOK_URL = _sget("webhook_url", "")
    SMS_WEBHOOK_TOKEN = _sget("webhook_token", "")


def _apply_remote_build_from_parser(parser: configparser.ConfigParser) -> None:
    global REMOTE_BUILD_ENABLED, REMOTE_BUILD_HOST, REMOTE_BUILD_PORT, REMOTE_BUILD_USER
    global REMOTE_BUILD_AUTH_MODE, REMOTE_BUILD_PASSWORD, REMOTE_BUILD_SSH_KEY
    global REMOTE_BUILD_CACHE_DIR, REMOTE_BUILD_CLEAN_SECRETS

    def _rget(key: str, fallback: str = "") -> str:
        if parser.has_option("remote_build", key):
            return _strip_comment(parser.get("remote_build", key, fallback=fallback))
        return fallback

    REMOTE_BUILD_ENABLED = _as_bool(_rget("enabled", "false"), False)
    REMOTE_BUILD_HOST = _rget("host", "")
    REMOTE_BUILD_PORT = _as_int(_rget("port", "22"), 22, 1, 65535)
    REMOTE_BUILD_USER = _rget("username", "")
    amode = _rget("auth_mode", "password").strip().lower()
    REMOTE_BUILD_AUTH_MODE = amode if amode in ("password", "ssh_key") else "password"
    REMOTE_BUILD_PASSWORD = _rget("password", "")
    REMOTE_BUILD_SSH_KEY = _rget("ssh_private_key", "").replace("\\n", "\n")
    REMOTE_BUILD_CACHE_DIR = _rget("cache_dir", "~/.cache/soilmonitor-esphome") or "~/.cache/soilmonitor-esphome"
    REMOTE_BUILD_CLEAN_SECRETS = _as_bool(_rget("clean_remote_secrets", "true"), True)


def reload_sms_settings() -> None:
    """Hot-reload [sms_alerts] from PARMS_PATH and sync STARTUP_PARMS_SHA256 cleanly."""
    global STARTUP_PARMS_SHA256
    path = ensure_parms_file()
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(path, encoding="utf-8-sig")
    _apply_sms_from_parser(parser)
    STARTUP_PARMS_SHA256 = compute_file_sha256(path)


def reload_remote_build_settings() -> None:
    """Hot-reload [remote_build] from PARMS_PATH cleanly without marking restart_required."""
    global STARTUP_PARMS_SHA256
    path = ensure_parms_file()
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(path, encoding="utf-8-sig")
    _apply_remote_build_from_parser(parser)
    STARTUP_PARMS_SHA256 = compute_file_sha256(path)
