"""CPU-isolated multiprocessing analytics executed in ProcessPoolExecutor.

Mirrors multiStreamRSI's parallel analytics philosophy without blocking the asyncio
MQTT ingestion or HTTP web server loops. Computes linear drying rates (%/hr),
irrigation jump detection, 24h min/avg/max moisture, and RSSI stability per node.
"""

from __future__ import annotations

from typing import Any


def compute_sensor_analytics_batch(
    history_by_sensor: dict[str, list[dict[str, Any]]],
    *,
    irrigation_jump_pct: float = 12.0,
) -> dict[str, dict[str, Any]]:
    """Pure-Python batch computation suitable for ProcessPoolExecutor pickling."""
    results: dict[str, dict[str, Any]] = {}

    for device_id, points in history_by_sensor.items():
        valid = [p for p in points if p.get("moisture_pct") is not None]
        if not valid:
            results[device_id] = {
                "sample_count": len(points),
                "drying_rate_pct_per_hr": None,
                "min_moisture_pct": None,
                "max_moisture_pct": None,
                "avg_moisture_pct": None,
                "avg_rssi_dbm": None,
                "last_irrigation_ts": None,
                "irrigation_events": 0,
            }
            continue

        pcts = [float(p["moisture_pct"]) for p in valid]
        rssis = [int(p["rssi_dbm"]) for p in valid if p.get("rssi_dbm") is not None]

        # Detect irrigation surges
        last_irrig_ts = None
        irrig_count = 0
        for idx in range(1, len(valid)):
            delta = float(valid[idx]["moisture_pct"]) - float(valid[idx - 1]["moisture_pct"])
            if delta >= float(irrigation_jump_pct):
                irrig_count += 1
                last_irrig_ts = int(valid[idx]["ts"])

        # Ordinary least-squares slope since most recent irrigation (or full window)
        slope_window = [p for p in valid if last_irrig_ts is None or int(p["ts"]) >= last_irrig_ts]
        slope_pct_hr = None
        if len(slope_window) >= 3:
            t0 = float(slope_window[0]["ts"])
            xs = [(float(p["ts"]) - t0) / 3600.0 for p in slope_window]
            ys = [float(p["moisture_pct"]) for p in slope_window]
            span_h = xs[-1] - xs[0]
            if span_h >= 0.25:
                mx = sum(xs) / len(xs)
                my = sum(ys) / len(ys)
                denom = sum((x - mx) ** 2 for x in xs)
                if denom > 1e-6:
                    numer = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                    slope_pct_hr = round(numer / denom, 2)

        results[device_id] = {
            "sample_count": len(valid),
            "drying_rate_pct_per_hr": slope_pct_hr,
            "min_moisture_pct": round(min(pcts), 1),
            "max_moisture_pct": round(max(pcts), 1),
            "avg_moisture_pct": round(sum(pcts) / len(pcts), 1),
            "avg_rssi_dbm": round(sum(rssis) / len(rssis), 1) if rssis else None,
            "last_irrigation_ts": last_irrig_ts,
            "irrigation_events": irrig_count,
        }

    return results
