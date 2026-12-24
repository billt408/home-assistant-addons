#!/usr/bin/env python3
"""Sensor Monitor — Parallel Async & Multiprocessing HA Add-on Engine.

Patterned directly after multiStreamRSI.py's fault-isolated asyncio worker
architecture (WORKER_REGISTRY + run_worker_isolated + single-owner Coordinator)
paired with ProcessPoolExecutor for multi-sensor analytics off the event loop.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import uuid4

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from lib.soilmonitor import config as _cfg  # noqa: E402
from lib.soilmonitor.coordinator import SoilCoordinator  # noqa: E402
from lib.soilmonitor.mqtt_ingestor import MqttIngestorWorker  # noqa: E402
from lib.soilmonitor.parms_watcher import ParmsWatcher  # noqa: E402
from lib.soilmonitor.sms_alerter import SmsAlerterWorker  # noqa: E402
from lib.soilmonitor.storage import SoilStorage  # noqa: E402
from lib.soilmonitor.web_server import SoilWebServer  # noqa: E402

RUN_ID = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
_RESTART_EXIT_CODE = 75
_RESTART_LOCK = threading.Lock()
_RESTART_REQUESTED = False
_SHUTDOWN_EVENT: asyncio.Event | None = None
_MAIN_LOOP: asyncio.AbstractEventLoop | None = None

WORKER_REGISTRY: dict[str, dict] = {}


def request_graceful_restart(reason: str = "dashboard_request") -> bool:
    global _RESTART_REQUESTED
    with _RESTART_LOCK:
        if _RESTART_REQUESTED:
            return False
        _RESTART_REQUESTED = True
        loop = _MAIN_LOOP
        ev = _SHUTDOWN_EVENT

    pw = (WORKER_REGISTRY.get("PARMS_WATCHER") or {}).get("worker")
    if pw is not None and hasattr(pw, "mark_restarting"):
        pw.mark_restarting(True)
    logging.warning("GRACEFUL_RESTART_REQUESTED reason=%s run_id=%s", reason, RUN_ID)
    if loop is not None and ev is not None and not loop.is_closed():
        loop.call_soon_threadsafe(loop.call_later, 0.25, ev.set)
    return True


async def run_worker_isolated(name: str, coro_fn, coordinator: SoilCoordinator) -> None:
    """Keep all sibling workers alive if an individual background worker faults."""
    try:
        await coro_fn()
    except asyncio.CancelledError:
        logging.info("WORKER_CANCELLED worker=%s", name)
        raise
    except Exception as exc:
        coordinator.set_connected(name, False, str(exc))
        logging.error("WORKER_CRASHED worker=%s error=%s detail=%s", name, type(exc).__name__, exc)
        await asyncio.Event().wait()


async def run_engine(port_override: int | None = None, ini_override: str | None = None) -> int:
    global _RESTART_REQUESTED, _SHUTDOWN_EVENT, _MAIN_LOOP
    with _RESTART_LOCK:
        _RESTART_REQUESTED = False
        _MAIN_LOOP = asyncio.get_running_loop()
        _SHUTDOWN_EVENT = asyncio.Event()

    parms_path = _cfg.load_settings(ini_override=ini_override)
    if port_override is not None:
        _cfg.DASHBOARD_PORT = int(port_override)

    storage = SoilStorage(_cfg.DB_PATH)
    executor = ProcessPoolExecutor(max_workers=_cfg.ANALYTICS_MAX_WORKERS) if _cfg.ANALYTICS_ENABLED else None
    coordinator = SoilCoordinator(storage, RUN_ID, executor=executor)
    coordinator.app_log_handler.install_on_root()
    logging.info(
        "STARTUP version=%s run_id=%s parms=%s mqtt=%s:%d prefix=%s web_port=%d workers=%d",
        _cfg.APP_VERSION,
        RUN_ID,
        parms_path,
        _cfg.MQTT_HOST,
        _cfg.MQTT_PORT,
        _cfg.MQTT_TOPIC_PREFIX,
        _cfg.DASHBOARD_PORT,
        _cfg.ANALYTICS_MAX_WORKERS,
    )

    sms_worker = SmsAlerterWorker(coordinator)
    coordinator.attach_sms_worker(sms_worker)
    mqtt_worker = MqttIngestorWorker(coordinator)
    coordinator.attach_mqtt_worker(mqtt_worker)
    parms_watcher = ParmsWatcher(coordinator, poll_interval_seconds=2.0)
    web_server = SoilWebServer(
        coordinator,
        host=_cfg.DASHBOARD_HOST,
        port=_cfg.DASHBOARD_PORT,
        request_restart_fn=request_graceful_restart,
    )

    specs = [
        ("STORAGE_WORKER", coordinator.run_storage_worker, coordinator),
        ("MQTT_INGESTOR", mqtt_worker.run, mqtt_worker),
        ("ANALYTICS_POOL", coordinator.run_analytics_pool_worker, coordinator),
        ("STALE_WATCHDOG", coordinator.run_stale_watchdog, coordinator),
        ("SMS_ALERTER", sms_worker.run, sms_worker),
        ("PARMS_WATCHER", parms_watcher.run, parms_watcher),
        ("WEB_ADMIN_PANEL", web_server.run, web_server),
    ]

    tasks = []
    for name, fn, obj in specs:
        task = asyncio.create_task(run_worker_isolated(name, fn, coordinator), name=name)
        WORKER_REGISTRY[name] = {"worker": obj, "task": task}
        tasks.append(task)

    try:
        await _SHUTDOWN_EVENT.wait()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        storage.close()

    return _RESTART_EXIT_CODE if _RESTART_REQUESTED else 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Sensor Monitor Home Assistant Add-on")
    parser.add_argument("--port", type=int, default=None, help="Override HTTP/Ingress port (default 7124)")
    parser.add_argument("--ini", type=str, default=None, help="Optional path to parms.ini")
    args = parser.parse_args()

    try:
        return asyncio.run(run_engine(port_override=args.port, ini_override=args.ini))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
