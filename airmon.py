#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["bleak==3.1.0"]
# ///
"""Request one AirMon measurement over Bluetooth LE on Linux."""

import argparse
import asyncio
import ctypes
import ctypes.util
import errno
import json
import math
import os
import select
import socket
import struct
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from airmon_db import DEFAULT_DB_PATH, c_to_f, save_reading

SERVICE = "baeff316-6be0-4264-9401-142f3e28cf55"
REQUEST = "7121461c-7157-453f-b86c-31b691b135a9"

# Linux Bluetooth L2CAP / ATT constants
AF_BLUETOOTH = 31
SOCK_SEQPACKET = 5
BTPROTO_L2CAP = 0
BDADDR_LE_PUBLIC = 1
BDADDR_LE_RANDOM = 2
ATT_CID = 4
SOL_BLUETOOTH = 274
BT_SECURITY = 4
BT_SECURITY_MEDIUM = 2

# ATT opcodes
ATT_OP_ERROR_RSP = 0x01
ATT_OP_FIND_INFO_REQ = 0x04
ATT_OP_FIND_INFO_RSP = 0x05
ATT_OP_READ_BY_TYPE_REQ = 0x08
ATT_OP_READ_BY_TYPE_RSP = 0x09
ATT_OP_READ_BY_GROUP_TYPE_REQ = 0x10
ATT_OP_READ_BY_GROUP_TYPE_RSP = 0x11
ATT_OP_WRITE_REQ = 0x12
ATT_OP_WRITE_RSP = 0x13
ATT_OP_HANDLE_VALUE_NTF = 0x1B
ATT_OP_HANDLE_VALUE_IND = 0x1D
ATT_OP_HANDLE_VALUE_CFM = 0x1E

UUID_PRIMARY_SERVICE = 0x2800
UUID_CHARACTERISTIC = 0x2803
UUID_CCCD = 0x2902


class _SockaddrL2(ctypes.Structure):
    _fields_ = [
        ("l2_family", ctypes.c_uint16),
        ("l2_psm", ctypes.c_uint16),
        ("l2_bdaddr", ctypes.c_uint8 * 6),
        ("l2_cid", ctypes.c_uint16),
        ("l2_bdaddr_type", ctypes.c_uint8),
    ]


_libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)


def _make_l2cap_addr(address: str, cid: int, addr_type: int) -> _SockaddrL2:
    sa = _SockaddrL2()
    sa.l2_family = AF_BLUETOOTH
    sa.l2_psm = 0
    for i, octet in enumerate(reversed([int(part, 16) for part in address.split(":")])):
        sa.l2_bdaddr[i] = octet
    sa.l2_cid = cid
    sa.l2_bdaddr_type = addr_type
    return sa


def _set_sock_timeout(fd: int, seconds: float) -> None:
    sec = int(seconds)
    usec = int((seconds - sec) * 1_000_000)
    tv = struct.pack("ll", sec, usec)
    if _libc.setsockopt(fd, socket.SOL_SOCKET, socket.SO_RCVTIMEO, tv, len(tv)) < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))
    if _libc.setsockopt(fd, socket.SOL_SOCKET, socket.SO_SNDTIMEO, tv, len(tv)) < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def _decode_att_uuid(raw: bytes) -> str:
    if len(raw) == 2:
        return f"{struct.unpack('<H', raw)[0]:04x}"
    if len(raw) == 16:
        return str(uuid.UUID(bytes=bytes(reversed(raw))))
    return raw.hex()


class AirMonAttClient:
    """Direct Linux L2CAP ATT client for AirMon.

    AirMon's BLE firmware has a GATT bug where FIND_INFORMATION responses inside
    the vendor service emit 16-bit UUIDs (such as the 0x2902 CCCD) in 128-bit
    format with uninitialized trailing bytes from the preceding characteristic
    UUID, and returns Attribute Not Found across handle gaps (0x000a..0x001a).
    BlueZ rejects/omits the vendor service as a result, so we speak ATT directly
    over an encrypted Linux L2CAP CID 4 socket.
    """

    def __init__(self, address: str, addr_type: int, connect_timeout: float, verbose: bool = False):
        self.address = address
        self.addr_type = addr_type
        self.connect_timeout = connect_timeout
        self.verbose = verbose
        self.fd: int | None = None
        self._pending_notifications: list[tuple[int, bytes]] = []

    def __enter__(self) -> "AirMonAttClient":
        self.connect()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def connect(self) -> None:
        fd = _libc.socket(AF_BLUETOOTH, SOCK_SEQPACKET, BTPROTO_L2CAP)
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        try:
            local = _make_l2cap_addr("00:00:00:00:00:00", ATT_CID, BDADDR_LE_PUBLIC)
            if _libc.bind(fd, ctypes.byref(local), ctypes.sizeof(local)) < 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))

            sec = struct.pack("<BB", BT_SECURITY_MEDIUM, 0)
            if _libc.setsockopt(fd, SOL_BLUETOOTH, BT_SECURITY, sec, len(sec)) < 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))

            _set_sock_timeout(fd, self.connect_timeout)
            remote = _make_l2cap_addr(self.address, ATT_CID, self.addr_type)
            if _libc.connect(fd, ctypes.byref(remote), ctypes.sizeof(remote)) < 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))
            self.fd = fd
            if self.verbose:
                print(f"Connected over encrypted L2CAP ATT to {self.address}", file=sys.stderr)
        except BaseException:
            os.close(fd)
            raise

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def _read_pdu(self, timeout: float) -> bytes:
        assert self.fd is not None
        ready, _, _ = select.select([self.fd], [], [], timeout)
        if not ready:
            raise TimeoutError("Timed out waiting for ATT response.")
        pkt = os.read(self.fd, 512)
        if not pkt:
            raise RuntimeError("AirMon disconnected unexpectedly.")
        return pkt

    def _request(self, req: bytes, timeout: float = 5.0) -> bytes:
        assert self.fd is not None
        os.write(self.fd, req)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for ATT response.")
            pkt = self._read_pdu(remaining)
            op = pkt[0]
            if op == ATT_OP_HANDLE_VALUE_NTF and len(pkt) >= 3:
                handle = struct.unpack_from("<H", pkt, 1)[0]
                payload = pkt[3:]
                if self.verbose:
                    print(f"Notification (0x{handle:04x}): {payload.hex(' ')}", file=sys.stderr)
                self._pending_notifications.append((handle, payload))
                continue
            if op == ATT_OP_HANDLE_VALUE_IND and len(pkt) >= 3:
                handle = struct.unpack_from("<H", pkt, 1)[0]
                payload = pkt[3:]
                os.write(self.fd, bytes([ATT_OP_HANDLE_VALUE_CFM]))
                if self.verbose:
                    print(f"Indication (0x{handle:04x}): {payload.hex(' ')}", file=sys.stderr)
                self._pending_notifications.append((handle, payload))
                continue
            return pkt

    def discover_request_handles(self) -> tuple[int, int]:
        """Discover (request_value_handle, request_cccd_handle) dynamically."""
        # 1. Discover primary services via READ_BY_GROUP_TYPE (0x2800).
        service_range: tuple[int, int] | None = None
        start = 0x0001
        while start <= 0xFFFF:
            resp = self._request(
                struct.pack("<BHHH", ATT_OP_READ_BY_GROUP_TYPE_REQ, start, 0xFFFF, UUID_PRIMARY_SERVICE)
            )
            if resp[0] == ATT_OP_ERROR_RSP:
                break
            if resp[0] != ATT_OP_READ_BY_GROUP_TYPE_RSP or len(resp) < 2:
                raise RuntimeError(f"Unexpected ATT primary service response: {resp.hex(' ')}")
            dlen = resp[1]
            data = resp[2:]
            last_end = start
            for off in range(0, len(data), dlen):
                s_h, e_h = struct.unpack_from("<HH", data, off)
                svc_uuid = _decode_att_uuid(data[off + 4 : off + dlen]).lower()
                if self.verbose:
                    print(f"Service: {svc_uuid} (0x{s_h:04x}..0x{e_h:04x})", file=sys.stderr)
                if svc_uuid == SERVICE:
                    service_range = (s_h, e_h)
                last_end = e_h
            if last_end == 0xFFFF:
                break
            start = last_end + 1

        if service_range is None:
            raise RuntimeError("The device does not expose the AirMon VSP service.")

        svc_start, svc_end = service_range

        # 2. Discover characteristics in the AirMon service via READ_BY_TYPE (0x2803).
        chars: list[tuple[int, int, int, str]] = []
        start = svc_start
        while start <= svc_end:
            resp = self._request(
                struct.pack("<BHHH", ATT_OP_READ_BY_TYPE_REQ, start, svc_end, UUID_CHARACTERISTIC)
            )
            if resp[0] == ATT_OP_ERROR_RSP:
                break
            if resp[0] != ATT_OP_READ_BY_TYPE_RSP or len(resp) < 2:
                raise RuntimeError(f"Unexpected ATT characteristic response: {resp.hex(' ')}")
            dlen = resp[1]
            data = resp[2:]
            last_h = start
            for off in range(0, len(data), dlen):
                decl_h = struct.unpack_from("<H", data, off)[0]
                props = data[off + 2]
                val_h = struct.unpack_from("<H", data, off + 3)[0]
                ch_uuid = _decode_att_uuid(data[off + 5 : off + dlen]).lower()
                chars.append((decl_h, props, val_h, ch_uuid))
                if self.verbose:
                    print(
                        f"  Characteristic: {ch_uuid} (decl=0x{decl_h:04x}, val=0x{val_h:04x}, props=0x{props:02x})",
                        file=sys.stderr,
                    )
                last_h = decl_h
            start = last_h + 1

        req_idx = next((i for i, c in enumerate(chars) if c[3] == REQUEST), None)
        if req_idx is None:
            raise RuntimeError("The device does not expose the AirMon request characteristic.")

        _decl_h, _props, val_h, _ch_uuid = chars[req_idx]
        desc_start = val_h + 1
        desc_end = chars[req_idx + 1][0] - 1 if req_idx + 1 < len(chars) else svc_end

        # 3. Discover the CCCD handle in desc_start..desc_end.
        # Match either a standard 16-bit 0x2902 UUID or AirMon's corrupted 128-bit
        # form whose first two little-endian bytes are 0x02 0x29 (0x2902).
        cccd_handle: int | None = None
        start = desc_start
        while start <= desc_end:
            resp = self._request(struct.pack("<BHH", ATT_OP_FIND_INFO_REQ, start, desc_end))
            if resp[0] == ATT_OP_ERROR_RSP:
                break
            if resp[0] != ATT_OP_FIND_INFO_RSP or len(resp) < 2:
                break
            fmt = resp[1]
            el_len = 4 if fmt == 1 else 18
            data = resp[2:]
            last_h = start
            for off in range(0, len(data), el_len):
                h = struct.unpack_from("<H", data, off)[0]
                u_raw = data[off + 2 : off + el_len]
                if len(u_raw) >= 2 and struct.unpack_from("<H", u_raw, 0)[0] == UUID_CCCD:
                    cccd_handle = h
                    if self.verbose:
                        print(
                            f"  CCCD: 0x{h:04x} (raw uuid={_decode_att_uuid(u_raw)})",
                            file=sys.stderr,
                        )
                    break
                last_h = h
            if cccd_handle is not None:
                break
            start = last_h + 1

        if cccd_handle is None:
            raise RuntimeError("Could not locate the AirMon request CCCD handle.")

        return val_h, cccd_handle

    def write_request(self, handle: int, payload: bytes, timeout: float = 5.0) -> None:
        if self.verbose:
            print(f"Write (0x{handle:04x}): {payload.hex(' ')}", file=sys.stderr)
        resp = self._request(struct.pack("<BH", ATT_OP_WRITE_REQ, handle) + payload, timeout=timeout)
        if resp[0] == ATT_OP_WRITE_RSP:
            return
        if resp[0] == ATT_OP_ERROR_RSP and len(resp) >= 5:
            err_code = resp[4]
            raise RuntimeError(
                f"ATT write error 0x{err_code:02x} on handle 0x{handle:04x}"
                + (" (insufficient authentication/encryption; try re-pairing)" if err_code in (0x05, 0x0F) else "")
            )
        raise RuntimeError(f"Unexpected ATT write response: {resp.hex(' ')}")

    def next_notification(self, timeout: float) -> tuple[int, bytes]:
        if self._pending_notifications:
            return self._pending_notifications.pop(0)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for an AirMon notification.")
            pkt = self._read_pdu(remaining)
            op = pkt[0]
            if op == ATT_OP_HANDLE_VALUE_NTF and len(pkt) >= 3:
                handle = struct.unpack_from("<H", pkt, 1)[0]
                payload = pkt[3:]
                if self.verbose:
                    print(f"Notification (0x{handle:04x}): {payload.hex(' ')}", file=sys.stderr)
                return handle, payload
            if op == ATT_OP_HANDLE_VALUE_IND and len(pkt) >= 3:
                assert self.fd is not None
                handle = struct.unpack_from("<H", pkt, 1)[0]
                payload = pkt[3:]
                os.write(self.fd, bytes([ATT_OP_HANDLE_VALUE_CFM]))
                if self.verbose:
                    print(f"Indication (0x{handle:04x}): {payload.hex(' ')}", file=sys.stderr)
                return handle, payload


def decode_measurement(packet: bytes) -> dict:
    if len(packet) < 16 or not packet.startswith(b"\x01\x02"):
        raise ValueError("Invalid AirMon measurement packet")
    date_fields = packet[2:8]
    timestamp = None
    if date_fields[:3] != b"\xff\xff\xff":
        year, month, day, hour, minute, second = date_fields
        try:
            timestamp = datetime(2000 + year, month, day, hour, minute, second)
        except ValueError:
            pass
    temperature, humidity, pm25, pm10 = struct.unpack_from("<hHHH", packet, 8)
    temp_c = temperature / 10
    return {
        "timestamp": (timestamp or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "timestamp_source": "sensor" if timestamp is not None else "host",
        "temperature_c": temp_c,
        "temperature_f": c_to_f(temp_c),
        "relative_humidity_percent": humidity / 10,
        "pm2_5": pm25,
        "pm10": pm10,
        "raw_hex": packet.hex(" "),
    }


def _addr_type_from_props(address: str, props: dict | None) -> int:
    if props:
        raw = props.get("AddressType")
        if raw == "public":
            return BDADDR_LE_PUBLIC
        if raw == "random":
            return BDADDR_LE_RANDOM
    # Static random BLE addresses have top two bits 0b11 in the first octet.
    first_octet = int(address.split(":")[0], 16)
    return BDADDR_LE_RANDOM if (first_octet & 0xC0) == 0xC0 else BDADDR_LE_PUBLIC


def _run_airmon_exchange(
    address: str,
    device_name: str | None,
    addr_type: int,
    connect_timeout: float,
    measurement_timeout: float,
    verbose: bool,
) -> dict:
    """Run the APK's BLE handshake (notify -> 0x40 -> 0x21 0x00 -> 0x21 -> 0x01 0x01 -> 0x01 0x02)."""
    with AirMonAttClient(address, addr_type, connect_timeout, verbose=verbose) as client:
        req_handle, cccd_handle = client.discover_request_handles()
        # Match BluetoothLeService.setNotifyValue's 100ms delay before enabling notifications.
        time.sleep(0.1)
        client.write_request(cccd_handle, b"\x01\x00")

        metadata: dict = {}
        sent_about = False
        sent_measure = False
        deadline = time.monotonic() + measurement_timeout

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Timed out waiting for an AirMon measurement.")
            try:
                handle, packet = client.next_notification(remaining)
            except TimeoutError as exc:
                raise RuntimeError("Timed out waiting for an AirMon measurement.") from exc

            if handle != req_handle:
                continue

            if packet.startswith(b"\x40") and len(packet) >= 4:
                metadata["battery_percent"] = packet[3]
                if not sent_about:
                    sent_about = True
                    client.write_request(req_handle, b"\x21\x00")
            elif packet.startswith(b"\x21") and len(packet) >= 3:
                metadata["hardware_version"] = packet[1]
                metadata["software_version"] = packet[2]
                if not sent_measure:
                    sent_measure = True
                    client.write_request(req_handle, b"\x01\x01")
            elif packet.startswith(b"\x01\x02") and len(packet) >= 16:
                return {
                    "device": device_name,
                    "address": address,
                    **metadata,
                    **decode_measurement(packet),
                }


async def take_measurement(
    device_target: str | None = None,
    *,
    scan_timeout: float = 10,
    connect_timeout: float = 30,
    measurement_timeout: float = 30,
    verbose: bool = False,
) -> dict:
    device = None
    if device_target is None:
        devices = await BleakScanner.discover(timeout=scan_timeout, return_adv=True)
        matches = [
            dev for dev, ad in devices.values()
            if (ad.local_name or dev.name or "").startswith("airmon")
            or SERVICE in (u.lower() for u in (ad.service_uuids or []))
        ]
        if not matches:
            raise RuntimeError("No AirMon advertised. Wake the sensor and retry, or pass its Bluetooth address.")
        if len(matches) > 1:
            choices = ", ".join(f"{dev.name} ({dev.address})" for dev in matches)
            raise RuntimeError(f"Multiple AirMons found. Specify a device name or address: {choices}")
        device = matches[0]
    elif len(device_target.split(":")) == 6:
        device = await BleakScanner.find_device_by_address(device_target, timeout=scan_timeout)
    else:
        device = await BleakScanner.find_device_by_name(device_target, timeout=scan_timeout)
        if device is None:
            raise RuntimeError(f"{device_target} did not advertise. Wake it or retry with its Bluetooth address.")

    props = (device.details or {}).get("props", {}) if device is not None else {}
    address = device.address if device is not None else device_target.upper()
    device_name = (device.name if device is not None else None) or props.get("Name")
    addr_type = _addr_type_from_props(address, props)
    is_paired = bool(props.get("Paired") and props.get("Bonded")) if props else True

    if device is not None and not is_paired:
        if verbose:
            print(f"Pairing with {device_name or address} via BlueZ first...", file=sys.stderr)
        async with BleakClient(device, pair=True, timeout=connect_timeout):
            pass
        # Give BlueZ a moment to tear down its ACL handle before opening L2CAP ATT.
        await asyncio.sleep(1.0)

    try:
        return await asyncio.to_thread(
            _run_airmon_exchange,
            address,
            device_name,
            addr_type,
            connect_timeout,
            measurement_timeout,
            verbose,
        )
    except OSError as exc:
        if exc.errno in (errno.ECONNREFUSED, errno.EHOSTDOWN, errno.ENOTCONN):
            raise RuntimeError(
                f"Could not connect to {device_name or address} ({exc.strerror}). "
                "Wake the sensor and retry, or verify it is paired."
            ) from exc
        if exc.errno in (errno.EBUSY, errno.EALREADY):
            raise RuntimeError(
                f"{device_name or address} is already connected in another Bluetooth client. Disconnect it and retry."
            ) from exc
        raise


async def read_airmon(args) -> dict:
    return await take_measurement(
        args.device,
        scan_timeout=args.scan_timeout,
        connect_timeout=args.connect_timeout,
        measurement_timeout=args.measurement_timeout,
        verbose=args.verbose,
    )


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("enter a positive number of seconds")
    return seconds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", nargs="?", help="exact Bluetooth name or address")
    parser.add_argument("--scan-timeout", type=positive_seconds, default=10)
    parser.add_argument("--connect-timeout", type=positive_seconds, default=30)
    parser.add_argument("--measurement-timeout", type=positive_seconds, default=30)
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument("--no-db", action="store_true", help="do not save readings to SQLite")
    parser.add_argument(
        "--interval",
        type=positive_seconds,
        default=None,
        help="repeat measurements every N seconds until interrupted",
    )
    parser.add_argument("--verbose", action="store_true", help="log GATT discovery and packets to stderr")
    args = parser.parse_args()

    async def run_once() -> dict:
        result = await read_airmon(args)
        if not args.no_db:
            saved = save_reading(result, db_path=args.db)
            result["id"] = saved["id"]
        return result

    try:
        if args.interval is None:
            result = asyncio.run(run_once())
            print(json.dumps(result, indent=2))
            return 0

        while True:
            started = time.monotonic()
            try:
                result = asyncio.run(run_once())
                print(json.dumps(result), flush=True)
            except (BleakError, OSError, RuntimeError) as exc:
                print(f"AirMon: {str(exc) or type(exc).__name__}", file=sys.stderr, flush=True)
            sleep_for = max(0.0, args.interval - (time.monotonic() - started))
            if sleep_for > 0:
                time.sleep(sleep_for)
    except KeyboardInterrupt:
        return 130
    except (BleakError, OSError, RuntimeError) as exc:
        print(f"AirMon: {str(exc) or type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
