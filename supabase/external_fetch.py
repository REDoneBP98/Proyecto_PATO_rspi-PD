#!/usr/bin/env python3
"""
external_fetch.py - rspi-PD second data source (validation)

Fetches hourly data from Open-Meteo (Forecast + Marine APIs, no API key needed)
and upserts it into the Supabase table `external_readings`.

Run hourly with cron, e.g.:
    5 * * * * cd /home/pi/rspi-pd && ./venv/bin/python external_fetch.py

Requirements:
    pip install requests python-dotenv

.env (same folder, never commit it):
    SUPABASE_URL=https://xxxx.supabase.co
    SUPABASE_SERVICE_KEY=your_service_role_key

Supabase table (needs a unique constraint on (timestamp, source)):
    external_readings(timestamp, source, wave_height_m, sea_temp_c,
                    sea_level_m, air_temp_c, humidity_pct, wind_kmh)
    ingestion_logs(created_at, job, level, message)
"""

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

# ---------------------------------------------------------------- config ----
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".keys")

SUPA_URL = os.environ.get("SUPABASE_URL")
SUPA_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
if not SUPA_URL or not SUPA_KEY:
    sys.exit("Missing SUPABASE_URL or SUPABASE_SERVICE_KEY in .keys")

# Coordinates: air/wind at the beach, marine at the offshore point
# (the marine model grid can return null right on the coast).
LAT, LON = 43.325, -1.971
MARINE_LAT, MARINE_LON = 43.36, -1.97

FORECAST_URL = "https://api.open-meteo.com/v1/forecast?latitude=43.325&longitude=-1.971&hourly=temperature_2m,relative_humidity_2m,wind_speed_10m&wind_speed_unit=kmh&timezone=UTC&past_days=1&forecast_days=1"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine?latitude=43.36&longitude=-1.97&hourly=wave_height,sea_surface_temperature,sea_level_height_msl&timezone=UTC&past_days=1&forecast_days=1"

HTTP_TIMEOUT_S = 10   # per request
MAX_ATTEMPTS = 3      # retries per API call

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    filename=LOG_DIR / "external_fetch.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

SUPA_HEADERS = {
    "apikey": SUPA_KEY,
    "Authorization": f"Bearer {SUPA_KEY}",
    "Content-Type": "application/json",
}


# --------------------------------------------------------------- helpers ----
def log_db(level: str, message: str) -> None:
    """Best-effort log row in Supabase. Never raises."""
    try:
        requests.post(
            f"{SUPA_URL}/rest/v1/ingestion_logs",
            headers=SUPA_HEADERS,
            json={"job": "external_fetch", "level": level, "message": message[:500]},
            timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        logging.warning("could not write ingestion_logs: %s", exc)


def get_hourly(url: str, params: dict):
    """GET an Open-Meteo endpoint with retries. Returns the `hourly` dict or None."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = requests.get(url, params=params, timeout=HTTP_TIMEOUT_S)
            resp.raise_for_status()
            data = resp.json()

            # Open-Meteo returns a list when several locations are requested;
            # take the first one so both shapes work.
            if isinstance(data, list):
                data = data[0] if data else {}
            if not isinstance(data, dict):
                raise ValueError(f"unexpected JSON type {type(data).__name__}: {str(data)[:200]}")
            if data.get("error"):
                raise ValueError(f"API error: {data.get('reason')}")

            hourly = data.get("hourly", {})
            if not hourly.get("time"):
                raise ValueError("empty response (no hourly.time)")
            return hourly
        except Exception as exc:  # noqa: BLE001
            logging.warning("attempt %d/%d failed for %s: %s",
                            attempt, MAX_ATTEMPTS, url, exc)
    log_db("ERROR", f"API failed after {MAX_ATTEMPTS} attempts: {url}")
    return None


def to_utc_iso(t: str) -> str:
    """Open-Meteo returns '2026-12-02T13:00' (UTC because we request timezone=UTC)."""
    return t + ":00Z"


# ---------------------------------------------------------------- fetchers --
def fetch_forecast() -> list[dict]:
    hourly = get_hourly(FORECAST_URL, {
        "latitude": LAT,
        "longitude": LON,
        "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m",
        "wind_speed_unit": "kmh",
        "timezone": "UTC",
        "past_days": 1,
        "forecast_days": 1,
    })
    if not hourly:
        return []
    return [
        {
            "timestamp": to_utc_iso(t),
            "air_temp_c": temp,
            "humidity_pct": hum,
            "wind_kmh": wind,
        }
        for t, temp, hum, wind in zip(
            hourly["time"],
            hourly["temperature_2m"],
            hourly["relative_humidity_2m"],
            hourly["wind_speed_10m"],
        )
    ]


def fetch_marine() -> list[dict]:
    hourly = get_hourly(MARINE_URL, {
        "latitude": MARINE_LAT,
        "longitude": MARINE_LON,
        "hourly": "wave_height,sea_surface_temperature,sea_level_height_msl",
        "timezone": "UTC",
        "past_days": 1,
        "forecast_days": 1,
    })
    if not hourly:
        return []
    return [
        {
            "timestamp": to_utc_iso(t),
            "wave_height_m": wave,
            "sea_temp_c": sea_t,
            "sea_level_m": level,
        }
        for t, wave, sea_t, level in zip(
            hourly["time"],
            hourly["wave_height"],
            hourly["sea_surface_temperature"],
            hourly["sea_level_height_msl"],
        )
    ]


# ----------------------------------------------------------------- upsert ---
def upsert(rows: list[dict]) -> int:
    """Insert rows into dim_weather; on timestamp conflict update only the
    columns sent in this request. Returns row count."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [r for r in rows if r["timestamp"] <= now_iso]
    rows = [r for r in rows if any(v is not None for k, v in r.items() if k != "timestamp")]
    if not rows:
        return 0

    resp = requests.post(
        f"{SUPA_URL}/rest/v1/dim_weather?on_conflict=timestamp",
        headers={**SUPA_HEADERS, "Prefer": "resolution=merge-duplicates"},
        json=rows,
        timeout=15,
    )
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    return len(rows)


# ------------------------------------------------------------------- main ---
def main() -> None:
    total = 0
    # Each API is isolated: one failing must not block the other.
    for name, fetch in (("marine", fetch_marine), ("forecast", fetch_forecast)):
        try:
            n = upsert(fetch())
            logging.info("%s: %d rows upserted", name, n)
            total += n
        except Exception as exc:  # noqa: BLE001
            logging.error("%s failed: %s", name, exc)
            log_db("ERROR", f"{name}: {exc}")

    logging.info("job finished, %d rows upserted in total", total)
    log_db("INFO", f"job finished, {total} rows upserted")


if __name__ == "__main__":
    main()