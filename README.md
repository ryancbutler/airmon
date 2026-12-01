# AirMon — Linux BLE Client & Web Dashboard

Local Linux CLI, SQLite logger, and zero-framework web dashboard for the **E3 Enterprise AirMon** palm-size Bluetooth Low Energy (BLE) indoor air quality monitor (Temperature, Relative Humidity, PM2.5, PM10, and battery level) — bringing the discontinued sensor back to life without its original mobile app.

<p align="center">
  <img src="docs/airmon-device.jpg" alt="E3 Enterprise AirMon palm-size air quality monitor" width="240" />
</p>

![AirMon Web Dashboard](docs/dashboard-desktop.png)

---

## Quick Start

Both `airmon.py` and `web.py` include [PEP 723](https://peps.python.org/pep-0723/) inline script metadata (`requires-python = ">=3.11"`, `bleak==3.1.0`).

### Option A: Run with `uv` (Recommended)

```bash
# Start the web dashboard (http://127.0.0.1:8765)
uv run web.py

# Or take a single CLI measurement (saves to airmon.db and prints JSON)
uv run airmon.py
```

### Option B: Run with `python3` + `venv`

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install bleak==3.1.0

# Start the web dashboard
python3 web.py

# Or take a single CLI measurement
python3 airmon.py
```

> **Platform requirement:** Linux with BlueZ. Because of an AirMon BLE firmware GATT quirk (see [How It Works](#how-it-works)), the client speaks ATT directly over Linux `AF_BLUETOOTH` L2CAP sockets.

---

## First-Time Connection

On a standard Linux desktop, **no manual Bluetooth pairing is required**—just run `uv run airmon.py` (or start `uv run web.py` and click **Measure Now**):

1. Ensure Bluetooth is powered on (`bluetoothctl power on`), the AirMon sensor is awake/advertising, and it is not connected to another device (such as a phone).
2. On the first run, the script automatically discovers the sensor, pairs and bonds with it through BlueZ, disconnects briefly, and connects over an encrypted L2CAP ATT channel to take the measurement.
3. Subsequent runs reuse the saved BlueZ bond and skip pairing automatically.

**Notes for initial pairing:**
- **Keep the sensor advertising**: Auto-pairing only runs when the sensor is seen during discovery. If you pass a MAC address directly while the sensor is not advertising, pairing is skipped and the connection only succeeds if the sensor is already bonded.
- **Headless Linux (e.g., Raspberry Pi / server)**: Automatic pairing relies on an active BlueZ pairing agent (desktop environments normally provide one). On a headless host, pair once manually before running the script:
  ```bash
  bluetoothctl
  # Inside bluetoothctl:
  power on
  agent NoInputNoOutput
  default-agent
  scan on        # wait for your airmon MAC address to appear
  pair AA:BB:CC:DD:EE:FF
  disconnect AA:BB:CC:DD:EE:FF
  quit
  ```

---

## Running the Web Dashboard (`web.py`)

```bash
uv run web.py
```

Then open **http://127.0.0.1:8765** in your browser.

### Web Server Options

| Flag | Default | Description |
| --- | --- | --- |
| `--host` | `127.0.0.1` | Bind address (use `0.0.0.0` to access from other devices on your LAN) |
| `--port` | `8765` | HTTP port |
| `--db` | `./airmon.db` | Path to the SQLite database file |
| `--device` | *(auto-discover)* | Exact Bluetooth name (e.g. `airmon-xxxx`) or MAC address (`AA:BB:CC:DD:EE:FF`) |
| `--poll-interval` | *(disabled)* | Automatically trigger a BLE measurement every `N` seconds |
| `--verbose` | `false` | Log HTTP requests, GATT discovery, and raw ATT packets |

### Examples

```bash
# Dashboard with automatic measurements every 5 minutes
uv run web.py --poll-interval 300

# Bind on all interfaces targeting a specific sensor MAC address
uv run web.py --host 0.0.0.0 --port 8765 --device AA:BB:CC:DD:EE:FF --verbose
```

### Dashboard Features

- **Measure Now**: Triggers an on-demand BLE reading (~15–20 seconds) without blocking the UI.
- **Air Quality Classification**: Color-coded EPA PM2.5 status (`Good` ≤ 12, `Moderate` ≤ 35, `Sensitive` ≤ 55, `Unhealthy` ≤ 150, `Hazardous` > 150 µg/m³).
- **Summary Cards**: Latest Temperature, Humidity, PM2.5, PM10, and **Battery** (percentage, visual charge bar, `Full`/`Good`/`Medium`/`Low ≤ 20%` status, and range Min / Avg / Max statistics), plus device HW/SW versions.
- **Interactive SVG Charts**: Dual-axis **Temperature & Humidity** and shared-axis **PM2.5 & PM10** trend charts with hover tooltips.
- **Time Range Filters**: `24H`, `7D`, `30D`, and `All`.
- **Unit Toggle**: Switch between `°F` and `°C` (persisted in SQLite).
- **Data Management**: Export filtered readings to CSV (`/api/export.csv`) or delete individual entries.
- **Live Sync**: Automatically refreshes every 15 seconds so readings logged via `airmon.py` appear without reloading.

### Mobile View

<p>
  <img src="docs/dashboard-mobile.png" alt="AirMon Mobile Dashboard" width="320" />
</p>

---

## Running the CLI (`airmon.py`)

```bash
# Auto-discover an AirMon sensor, take one reading, save to airmon.db, and print JSON
uv run airmon.py

# Target a specific device by name or Bluetooth MAC address
uv run airmon.py AA:BB:CC:DD:EE:FF

# Continuous polling every 60 seconds (newline-delimited JSON)
uv run airmon.py --interval 60

# Read without saving to SQLite and print GATT/packet debug trace
uv run airmon.py --no-db --verbose
```

### CLI Options

| Argument / Flag | Default | Description |
| --- | --- | --- |
| `device` | *(optional)* | Positional exact Bluetooth name or MAC address |
| `--scan-timeout` | `10` | BLE scan timeout in seconds |
| `--connect-timeout` | `30` | BLE pairing / L2CAP connect timeout in seconds |
| `--measurement-timeout` | `30` | Timeout in seconds waiting for the measurement packet |
| `--db` | `./airmon.db` | SQLite database path |
| `--no-db` | `false` | Do not persist readings to SQLite |
| `--interval` | *(single shot)* | Repeat measurements every `N` seconds until `Ctrl+C` |
| `--verbose` | `false` | Log GATT discovery and ATT packets to `stderr` |

### Sample JSON Output

```json
{
  "device": "airmon",
  "address": "AA:BB:CC:DD:EE:FF",
  "battery_percent": 92,
  "hardware_version": 2,
  "software_version": 4,
  "timestamp": "2026-11-30T10:35:12-06:00",
  "timestamp_source": "host",
  "temperature_c": 22.4,
  "temperature_f": 72.3,
  "relative_humidity_percent": 45.2,
  "pm2_5": 6,
  "pm10": 9,
  "raw_hex": "01 02 ff ff ff 00 00 00 e0 00 c4 01 06 00 09 00",
  "id": 1
}
```

---

## How It Works

### Architecture Overview

```text
┌───────────────────┐       BLE (L2CAP ATT / CID 4)       ┌──────────────────┐
│   AirMon Sensor   │ ◄─────────────────────────────────► │    airmon.py     │
└───────────────────┘   Discover/Pair via BlueZ (Bleak)   │  (BLE + Decoder) │
                                                          └────────┬─────────┘
                                                                   │
                                     ┌─────────────────────────────┼────────────────────┐
                                     ▼                             ▼                    │
                           ┌──────────────────┐          ┌──────────────────┐           │
                           │    airmon.db     │ ◄──────► │      web.py      │           │
                           │ (SQLite, WAL)    │          │ (MeasureManager  │           │
                           └──────────────────┘          │  + HTTP API)     │           │
                                                         └────────┬─────────┘           │
                                                                  │ HTTP/JSON           │
                                                                  ▼                     │
                                                         ┌──────────────────┐           │
                                                         │ static/ (Web UI) │           │
                                                         └──────────────────┘           │
```

### 1. Discovery & Pairing (`take_measurement` in `airmon.py`)

1. **Discovery**: Uses `BleakScanner` to find a device advertising either a name starting with `airmon` or the AirMon vendor service UUID (`baeff316-6be0-4264-9401-142f3e28cf55`), unless an explicit device name or MAC address is passed.
2. **Address Type**: Reads `AddressType` (`public` or `random`) from BlueZ D-Bus properties, falling back to checking the top two bits of the first MAC octet (`0xC0` = static random).
3. **First-Time Pairing**: Checks BlueZ's `Paired` and `Bonded` properties. If the device isn't bonded yet, it pairs via `BleakClient(device, pair=True)`, disconnects, and waits 1 second for BlueZ to release the ACL link before opening the raw L2CAP socket.

### 2. Why Direct Linux L2CAP ATT Is Used (`AirMonAttClient`)

AirMon's BLE firmware contains a GATT bug in its vendor service:
- `ATT_FIND_INFORMATION` responses emit 16-bit descriptor UUIDs (such as the `0x2902` CCCD) encoded as **128-bit UUIDs with uninitialized trailing bytes** left over from the preceding characteristic UUID.
- Handle ranges contain gaps (`0x000a..0x001a`) that return `Attribute Not Found`.

BlueZ's GATT cache rejects or omits the vendor service when it encounters these malformed descriptors. To work around this reliably without patching BlueZ, `AirMonAttClient` opens an encrypted (`BT_SECURITY_MEDIUM`) Linux `AF_BLUETOOTH` `SOCK_SEQPACKET` L2CAP socket directly on ATT CID `4` via `ctypes`/`libc` and performs dynamic ATT discovery:

1. `READ_BY_GROUP_TYPE` (`0x2800`) to find the handle range for service `baeff316-6be0-4264-9401-142f3e28cf55`.
2. `READ_BY_TYPE` (`0x2803`) within the service to locate the request characteristic `7121461c-7157-453f-b86c-31b691b135a9`.
3. `FIND_INFORMATION` after the request value handle, matching either a standard 16-bit `0x2902` CCCD or AirMon's corrupted 128-bit form whose first two little-endian bytes are `0x02 0x29`.

### 3. BLE Handshake & Measurement Sequence

Derived from the AirMon Android app (`BluetoothLeService`), each measurement follows this exact exchange on the request characteristic:

| Step | Direction | Target | Payload | Meaning |
| --- | --- | --- | --- | --- |
| 1 | Client → Sensor | Request CCCD | `01 00` | Enable notifications (after a 100 ms delay) |
| 2 | Sensor → Client | Notification | `40 ?? ?? <bat>` | Initial status; byte `3` is `battery_percent` |
| 3 | Client → Sensor | Request Value | `21 00` | Request hardware & software versions |
| 4 | Sensor → Client | Notification | `21 <hw> <sw>` | Byte `1` = `hardware_version`, byte `2` = `software_version` |
| 5 | Client → Sensor | Request Value | `01 01` | Start air quality measurement |
| 6 | Sensor → Client | Notification | `01 02 ...` (≥ 16 bytes) | Completed measurement payload |

### 4. Measurement Packet Format (`decode_measurement`)

The `0x01 0x02` notification packet is decoded as follows:

| Bytes | Type | Field | Notes |
| --- | --- | --- | --- |
| `0..1` | `bytes` | Header | Fixed `0x01 0x02` |
| `2..7` | `6 × uint8` | Sensor RTC Timestamp | `[year-2000, month, day, hour, minute, second]`. If bytes `2..4` are `ff ff ff` (or invalid), the host's local timezone timestamp is used (`timestamp_source: "host"` vs `"sensor"`). |
| `8..9` | `int16` (LE) | Temperature | Divide by `10` for °C (`temperature_f` is computed from °C) |
| `10..11` | `uint16` (LE) | Relative Humidity | Divide by `10` for `% RH` |
| `12..13` | `uint16` (LE) | PM2.5 | µg/m³ |
| `14..15` | `uint16` (LE) | PM10 | µg/m³ |

### 5. Storage & Concurrency (`airmon_db.py` & `web.py`)

- **SQLite WAL Mode**: `airmon.db` runs with `PRAGMA journal_mode=WAL`, allowing `airmon.py --interval ...` and `web.py` to access the same database concurrently.
- **Serialized BLE Access**: Inside `web.py`, `MeasureManager` guards BLE measurements with a lock so simultaneous UI clicks, API requests, or background `--poll-interval` ticks never collide on the Bluetooth adapter.

---

## HTTP API Reference (`web.py`)

| Method & Path | Description |
| --- | --- |
| `GET /` | Serves the dashboard (`static/index.html`) |
| `GET /api/readings?range=all&limit=500` | Returns `latest`, `readings` (up to 5,000), `stats` (min/avg/max), `settings`, and `measure_status`. `range` accepts `24h`, `7d`, `30d`, or `all`. |
| `GET /api/status` | Returns live `measure_status` (`in_progress`, `started_at`, `last_completed_at`, `last_error`) and `latest_id`. |
| `POST /api/measure` | Starts a measurement asynchronously (`202 Accepted`, or `409 Conflict` if one is already running). Accepts optional JSON `{"device": "..."}`. Pass `?sync=1` to wait and return the saved reading directly. |
| `POST /api/settings` | Updates settings. Currently accepts `{"temp_unit": "F"}` or `{"temp_unit": "C"}`. |
| `DELETE /api/readings/<id>` | Deletes a stored reading by its integer ID. |
| `GET /api/export.csv?range=all` | Downloads up to 5,000 readings for the given range as `airmon-readings.csv`. |

---

## Database Schema (`airmon.db`)

- **`readings`**: `id`, `recorded_at` (ISO-8601, indexed descending), `timestamp_source`, `device`, `address`, `temperature_c`, `relative_humidity_percent`, `pm2_5`, `pm10`, `battery_percent`, `hardware_version`, `software_version`, `raw_hex`.
- **`settings`**: `key` (`PRIMARY KEY`), `value` (defaults `temp_unit` to `'F'`).

---

## Project Files

| File | Purpose |
| --- | --- |
| `airmon.py` | CLI entrypoint, Bleak discovery/pairing, raw Linux L2CAP ATT client, and packet decoder |
| `airmon_db.py` | SQLite initialization, WAL connections, CRUD helpers, and range statistics |
| `web.py` | Threaded HTTP server, JSON/CSV API, `MeasureManager`, and optional background poller |
| `static/index.html` | Dashboard markup |
| `static/app.js` | Frontend state, API polling, EPA AQI classification, and SVG chart rendering |
| `static/styles.css` | Dashboard styling |
| `airmon.db` | Local SQLite database (auto-created on first run) |

---

## Troubleshooting

- **"No AirMon advertised" / Connection refused**: Wake the sensor (press its button or move it near the host), ensure Bluetooth is powered on (`bluetoothctl power on`), and retry. If you know the MAC address, pass it directly (`uv run airmon.py AA:BB:CC:DD:EE:FF`).
- **"Already connected in another Bluetooth client" (`EBUSY` / `EALREADY`)**: Disconnect the AirMon from your phone app or any other host Bluetooth session before measuring.
- **ATT write error `0x05` or `0x0F` (insufficient authentication/encryption)**: Remove the old bond (`bluetoothctl remove <MAC>`) and let `airmon.py` re-pair cleanly.
- **"Multiple AirMons found"**: Pass a specific device name or MAC address via the positional argument in `airmon.py` or `--device` in `web.py`.
- **Inspecting BLE traffic**: Add `--verbose` to `airmon.py` or `web.py` to print discovered services, characteristics, CCCD handles, and hex packet dumps.
