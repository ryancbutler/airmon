#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak==3.1.0"]
# ///
"""Local web dashboard and API for AirMon readings backed by SQLite."""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import mimetypes
import sys
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from airmon import positive_seconds, take_measurement
from airmon_db import (
    DEFAULT_DB_PATH,
    delete_reading,
    get_latest_reading,
    get_setting,
    get_stats,
    init_db,
    list_readings,
    save_reading,
    set_setting,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


class MeasureManager:
    """Serializes Bluetooth measurements and exposes live status to the web UI."""

    def __init__(self, db_path: Path, default_device: str | None = None, verbose: bool = False):
        self.db_path = db_path
        self.default_device = default_device
        self.verbose = verbose
        self._lock = threading.Lock()
        self._in_progress = False
        self._started_at: str | None = None
        self._last_completed_at: str | None = None
        self._last_error: str | None = None
        self._last_reading: dict[str, Any] | None = None

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "in_progress": self._in_progress,
                "started_at": self._started_at,
                "last_completed_at": self._last_completed_at,
                "last_error": self._last_error,
            }

    def start(self, device: str | None = None) -> tuple[bool, dict[str, Any]]:
        with self._lock:
            if self._in_progress:
                return False, {
                    "in_progress": True,
                    "started_at": self._started_at,
                    "last_completed_at": self._last_completed_at,
                    "last_error": self._last_error,
                }
            self._in_progress = True
            self._started_at = datetime.now().astimezone().isoformat(timespec="seconds")
            self._last_error = None
            target = device or self.default_device

        thread = threading.Thread(target=self._run, args=(target,), daemon=True)
        thread.start()
        return True, self.status()

    def run_sync(self, device: str | None = None) -> dict[str, Any]:
        started, _ = self.start(device=device)
        if not started:
            raise RuntimeError("A measurement is already in progress.")
        while True:
            with self._lock:
                if not self._in_progress:
                    if self._last_error:
                        raise RuntimeError(self._last_error)
                    assert self._last_reading is not None
                    return self._last_reading
            time.sleep(0.2)

    def _run(self, target: str | None) -> None:
        error: str | None = None
        saved: dict[str, Any] | None = None
        try:
            reading = asyncio.run(take_measurement(target, verbose=self.verbose))
            saved = save_reading(reading, db_path=self.db_path)
        except BaseException as exc:  # noqa: BLE001
            error = str(exc) or type(exc).__name__
        finally:
            with self._lock:
                self._in_progress = False
                self._started_at = None
                self._last_completed_at = datetime.now().astimezone().isoformat(timespec="seconds")
                self._last_error = error
                if saved is not None:
                    self._last_reading = saved


def make_handler(db_path: Path, manager: MeasureManager):
    class AirMonHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            if manager.verbose:
                super().log_message(fmt, *args)

        def _send_bytes(
            self,
            body: bytes,
            content_type: str,
            status: int = HTTPStatus.OK,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for key, val in extra_headers.items():
                    self.send_header(key, val)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status=status)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            if length > 65536:
                raise ValueError("Request body too large")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object")
            return data

        def _serve_static(self, rel_path: str) -> None:
            candidate = (STATIC_DIR / rel_path).resolve()
            try:
                candidate.relative_to(STATIC_DIR.resolve())
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=HTTPStatus.FORBIDDEN)
                return
            if not candidate.is_file():
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
                return
            mime, _ = mimetypes.guess_type(str(candidate))
            content_type = f"{mime or 'application/octet-stream'}; charset=utf-8"
            self._send_bytes(candidate.read_bytes(), content_type)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/" or path == "/index.html":
                self._serve_static("index.html")
                return
            if path.startswith("/static/"):
                self._serve_static(path.removeprefix("/static/"))
                return

            if path == "/api/readings":
                range_key = (qs.get("range") or ["all"])[0]
                if range_key not in ("24h", "7d", "30d", "all"):
                    range_key = "all"
                try:
                    limit = int((qs.get("limit") or ["500"])[0])
                except ValueError:
                    limit = 500
                payload = {
                    "latest": get_latest_reading(db_path),
                    "readings": list_readings(db_path, range_key=range_key, limit=limit),
                    "stats": get_stats(db_path, range_key=range_key),
                    "settings": {"temp_unit": get_setting("temp_unit", "F", db_path)},
                    "measure_status": manager.status(),
                    "range": range_key,
                }
                self._send_json(payload)
                return

            if path == "/api/status":
                latest = get_latest_reading(db_path)
                self._send_json(
                    {
                        "measure_status": manager.status(),
                        "latest_id": latest["id"] if latest else None,
                    }
                )
                return

            if path == "/api/export.csv":
                range_key = (qs.get("range") or ["all"])[0]
                rows = list_readings(db_path, range_key=range_key, limit=5000)
                buf = io.StringIO()
                fields = [
                    "id",
                    "recorded_at",
                    "timestamp_source",
                    "device",
                    "address",
                    "temperature_c",
                    "temperature_f",
                    "relative_humidity_percent",
                    "pm2_5",
                    "pm10",
                    "battery_percent",
                    "hardware_version",
                    "software_version",
                ]
                writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
                self._send_bytes(
                    buf.getvalue().encode("utf-8"),
                    "text/csv; charset=utf-8",
                    extra_headers={"Content-Disposition": 'attachment; filename="airmon-readings.csv"'},
                )
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/api/measure":
                try:
                    body = self._read_json_body()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return
                device = body.get("device")
                sync = (qs.get("sync") or ["0"])[0] in ("1", "true", "yes")
                if sync:
                    try:
                        saved = manager.run_sync(device=device)
                        self._send_json({"reading": saved, "measure_status": manager.status()})
                    except RuntimeError as exc:
                        self._send_json(
                            {"error": str(exc), "measure_status": manager.status()},
                            status=HTTPStatus.SERVICE_UNAVAILABLE,
                        )
                    return
                started, st = manager.start(device=device)
                code = HTTPStatus.ACCEPTED if started else HTTPStatus.CONFLICT
                self._send_json({"started": started, "measure_status": st}, status=code)
                return

            if path == "/api/settings":
                try:
                    body = self._read_json_body()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return
                unit = str(body.get("temp_unit", "")).upper()
                if unit not in ("C", "F"):
                    self._send_json(
                        {"error": "temp_unit must be 'C' or 'F'"},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                set_setting("temp_unit", unit, db_path)
                self._send_json({"settings": {"temp_unit": unit}})
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/readings/"):
                raw_id = path.removeprefix("/api/readings/")
                try:
                    reading_id = int(raw_id)
                except ValueError:
                    self._send_json({"error": "Invalid reading id"}, status=HTTPStatus.BAD_REQUEST)
                    return
                deleted = delete_reading(reading_id, db_path)
                if not deleted:
                    self._send_json({"error": "Reading not found"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"deleted": reading_id})
                return

            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    return AirMonHandler


def _start_poller(manager: MeasureManager, interval: float, stop_event: threading.Event) -> None:
    def loop() -> None:
        while not stop_event.is_set():
            manager.start()
            if stop_event.wait(interval):
                break

    threading.Thread(target=loop, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite database path")
    parser.add_argument("--device", default=None, help="optional exact Bluetooth name or address")
    parser.add_argument(
        "--poll-interval",
        type=positive_seconds,
        default=None,
        help="optional automatic measurement interval in seconds",
    )
    parser.add_argument("--verbose", action="store_true", help="log HTTP and BLE details")
    args = parser.parse_args()

    init_db(args.db)
    manager = MeasureManager(args.db, default_device=args.device, verbose=args.verbose)
    stop_event = threading.Event()
    if args.poll_interval is not None:
        _start_poller(manager, args.poll_interval, stop_event)

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.db, manager))
    print(f"AirMon dashboard running at http://{args.host}:{args.port} (db: {args.db})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())
