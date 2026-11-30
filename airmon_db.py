"""SQLite storage layer for AirMon sensor readings and settings."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "airmon.db"


def c_to_f(temp_c: float) -> float:
    return round(temp_c * 9.0 / 5.0 + 32.0, 1)


def _connect(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                timestamp_source TEXT NOT NULL DEFAULT 'host',
                device TEXT,
                address TEXT NOT NULL,
                temperature_c REAL NOT NULL,
                relative_humidity_percent REAL NOT NULL,
                pm2_5 INTEGER NOT NULL,
                pm10 INTEGER NOT NULL,
                battery_percent INTEGER,
                hardware_version INTEGER,
                software_version INTEGER,
                raw_hex TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_readings_recorded_at
                ON readings (recorded_at DESC);

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            INSERT OR IGNORE INTO settings (key, value) VALUES ('temp_unit', 'F');
            """
        )
    return path


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["timestamp"] = item["recorded_at"]
    item["temperature_f"] = c_to_f(float(item["temperature_c"]))
    return item


def save_reading(reading: dict[str, Any], db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    init_db(db_path)
    recorded_at = str(
        reading.get("timestamp")
        or reading.get("recorded_at")
        or datetime.now().astimezone().isoformat(timespec="seconds")
    )
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO readings (
                recorded_at,
                timestamp_source,
                device,
                address,
                temperature_c,
                relative_humidity_percent,
                pm2_5,
                pm10,
                battery_percent,
                hardware_version,
                software_version,
                raw_hex
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recorded_at,
                str(reading.get("timestamp_source") or "host"),
                reading.get("device"),
                str(reading.get("address") or ""),
                float(reading["temperature_c"]),
                float(reading["relative_humidity_percent"]),
                int(reading["pm2_5"]),
                int(reading["pm10"]),
                int(reading["battery_percent"]) if reading.get("battery_percent") is not None else None,
                int(reading["hardware_version"]) if reading.get("hardware_version") is not None else None,
                int(reading["software_version"]) if reading.get("software_version") is not None else None,
                reading.get("raw_hex"),
            ),
        )
        row = conn.execute("SELECT * FROM readings WHERE id = ?", (cur.lastrowid,)).fetchone()
        assert row is not None
        return _row_to_dict(row)


def _cutoff_iso(range_key: str) -> str | None:
    now = datetime.now().astimezone()
    deltas = {
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
    }
    delta = deltas.get(range_key)
    if delta is None:
        return None
    return (now - delta).isoformat(timespec="seconds")


def list_readings(
    db_path: str | Path = DEFAULT_DB_PATH,
    range_key: str = "all",
    limit: int = 500,
) -> list[dict[str, Any]]:
    init_db(db_path)
    cutoff = _cutoff_iso(range_key)
    with _connect(db_path) as conn:
        if cutoff is not None:
            rows = conn.execute(
                """
                SELECT * FROM readings
                WHERE recorded_at >= ?
                ORDER BY recorded_at DESC, id DESC
                LIMIT ?
                """,
                (cutoff, max(1, min(limit, 5000))),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM readings
                ORDER BY recorded_at DESC, id DESC
                LIMIT ?
                """,
                (max(1, min(limit, 5000)),),
            ).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_latest_reading(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM readings ORDER BY recorded_at DESC, id DESC LIMIT 1"
        ).fetchone()
    return _row_to_dict(row) if row is not None else None


def get_stats(
    db_path: str | Path = DEFAULT_DB_PATH,
    range_key: str = "all",
) -> dict[str, Any]:
    init_db(db_path)
    cutoff = _cutoff_iso(range_key)
    query = """
        SELECT
            COUNT(*) AS count,
            MIN(temperature_c) AS temp_min_c,
            AVG(temperature_c) AS temp_avg_c,
            MAX(temperature_c) AS temp_max_c,
            MIN(relative_humidity_percent) AS humidity_min,
            AVG(relative_humidity_percent) AS humidity_avg,
            MAX(relative_humidity_percent) AS humidity_max,
            MIN(pm2_5) AS pm25_min,
            AVG(pm2_5) AS pm25_avg,
            MAX(pm2_5) AS pm25_max,
            MIN(pm10) AS pm10_min,
            AVG(pm10) AS pm10_avg,
            MAX(pm10) AS pm10_max,
            MIN(battery_percent) AS battery_min,
            AVG(battery_percent) AS battery_avg,
            MAX(battery_percent) AS battery_max
        FROM readings
    """
    params: tuple[Any, ...] = ()
    if cutoff is not None:
        query += " WHERE recorded_at >= ?"
        params = (cutoff,)
    with _connect(db_path) as conn:
        row = conn.execute(query, params).fetchone()
    if row is None or row["count"] == 0:
        return {"count": 0}
    return {
        "count": int(row["count"]),
        "temperature_c": {
            "min": round(float(row["temp_min_c"]), 1),
            "avg": round(float(row["temp_avg_c"]), 1),
            "max": round(float(row["temp_max_c"]), 1),
        },
        "temperature_f": {
            "min": c_to_f(float(row["temp_min_c"])),
            "avg": c_to_f(float(row["temp_avg_c"])),
            "max": c_to_f(float(row["temp_max_c"])),
        },
        "relative_humidity_percent": {
            "min": round(float(row["humidity_min"]), 1),
            "avg": round(float(row["humidity_avg"]), 1),
            "max": round(float(row["humidity_max"]), 1),
        },
        "pm2_5": {
            "min": int(row["pm25_min"]),
            "avg": round(float(row["pm25_avg"]), 1),
            "max": int(row["pm25_max"]),
        },
        "pm10": {
            "min": int(row["pm10_min"]),
            "avg": round(float(row["pm10_avg"]), 1),
            "max": int(row["pm10_max"]),
        },
        "battery_percent": (
            {
                "min": int(row["battery_min"]),
                "avg": round(float(row["battery_avg"]), 1),
                "max": int(row["battery_max"]),
            }
            if row["battery_min"] is not None
            else None
        ),
    }


def delete_reading(reading_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> bool:
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM readings WHERE id = ?", (reading_id,))
        return cur.rowcount > 0


def get_setting(key: str, default: str = "", db_path: str | Path = DEFAULT_DB_PATH) -> str:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else default


def set_setting(key: str, value: str, db_path: str | Path = DEFAULT_DB_PATH) -> None:
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
