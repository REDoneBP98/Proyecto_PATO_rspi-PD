"""
rspi-PD - Beach safety station (Raspberry Pi main program)

Sensing  : ultrasonic ranger (sea distance), DHT11 (temperature / humidity), mini PIR (swimmer motion)
Actuators: servo (flag), 16x2 LCD (status), buzzer (alarm)
Cloud    : Supabase REST API (long-format tables)

Table layout this script writes to:
    fact_readings        -> one row per sensor measurement   (sensor_id   -> dim_sensors.id)
    fact_actuator_event  -> one row per actuator action      (actuator_id -> dim_actuators.id)
    ingestion_logs       -> warnings / errors of this script

Required .env file (next to this script):
    SUPABASE_URL=https://<project-ref>.supabase.co
    SUPABASE_KEY=<service_role key>     # needed to insert when RLS is enabled. Keep it ONLY on the Pi.
"""
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from enum import Enum
from urllib import request
from urllib.error import HTTPError

import seeed_dht
from dotenv import load_dotenv
from grove.display.jhd1802 import JHD1802
from grove.gpio import GPIO
from grove.grove_mini_pir_motion_sensor import GroveMiniPIRMotionSensor
from grove.grove_servo import GroveServo
from grove.grove_ultrasonic_ranger import GroveUltrasonicRanger

# =======================================================================
# HARDWARE
# =======================================================================
lcd = JHD1802()                                  # I2C port
distance_sensor = GroveUltrasonicRanger(5)       # Ultrasonic ranger on D5
servo = GroveServo(12)                           # Servo on PWM (12)
motion_sensor = GroveMiniPIRMotionSensor(18)     # PIR motion sensor on D18
dht_sensor = seeed_dht.DHT("11", 16)             # Temperature & humidity on D16
buzzer = GPIO(22, GPIO.OUT)                      # Buzzer on D22


# =======================================================================
# CONFIGURATION
# =======================================================================
class Flag(Enum):
    GREEN = "Green"
    YELLOW = "Yellow"
    RED = "Red"


# These ids must match the rows of dim_flag in Supabase
FLAG_IDS = {Flag.GREEN: 1, Flag.YELLOW: 2, Flag.RED: 3}

# Servo angle that raises each flag (degrees)
SERVO_ANGLES = {Flag.GREEN: 5, Flag.YELLOW: 90, Flag.RED: 170}

# Distance sensor -> flag thresholds (cm). They don't have to be the real distances.
RED_FLAG_DISTANCE_CM = 5.0       # distance <= this  -> RED
YELLOW_FLAG_DISTANCE_CM = 20.0   # distance <= this  -> YELLOW, otherwise GREEN

MEASURE_INTERVAL_S = 4           # distance / temperature / humidity are sampled every N seconds
LOOP_INTERVAL_S = 1              # main loop period (PIR is checked every loop while the flag is RED)
ALERT_MESSAGE_PAUSE_S = 2        # time the first swimmer-alert screen stays on the LCD

# Codes that must exist in dim_sensors.code / dim_actuators.code
SENSOR_CODES = ["distance_cm", "temp_c", "humidity_pct", "pir_detected"]
ACTUATOR_CODES = ["lcd", "servo", "buzzer"]

# =======================================================================
# SUPABASE
# =======================================================================
load_dotenv()
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    sys.exit("SUPABASE_URL and SUPABASE_KEY must be defined in the .env file")

REST_URL = SUPABASE_URL.rstrip("/") + "/rest/v1/"
BASE_HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
}

_last_log_time = {}  # message -> last time it was sent (avoids flooding ingestion_logs)


def insert_rows(table, rows):
    """Insert a list of rows into a Supabase table with ONE request. Returns True on success."""
    if not rows:
        return True
    headers = {**BASE_HEADERS, "Prefer": "return=minimal"}
    req = request.Request(
        REST_URL + table,
        data=json.dumps(rows).encode(),
        method="POST",
        headers=headers,
    )
    try:
        request.urlopen(req, timeout=10).close()
        print(f"[{table}] {len(rows)} row(s) saved", flush=True)
        return True
    except HTTPError as e:
        print(f"[{table}] HTTP error {e.code}: {e.read().decode()}", flush=True)
    except Exception as e:
        print(f"[{table}] upload failed: {e}", flush=True)
    return False


def log_ingestion(level, message):
    """Best-effort log entry in ingestion_logs (same message at most once per minute)."""
    now = time.time()
    if now - _last_log_time.get(message, 0) < 60:
        return
    _last_log_time[message] = now
    insert_rows("ingestion_logs", [{"job": "rpi_main", "level": level, "message": message}])


def load_ids(table, expected_codes):
    """Read {code: id} from a dimension table and check that every expected code exists."""
    req = request.Request(REST_URL + table + "?select=id,code", headers=BASE_HEADERS)
    try:
        with request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except Exception as e:
        sys.exit(f"Could not read {table} from Supabase: {e}")

    ids = {row["code"]: row["id"] for row in data if row.get("code")}
    missing = [code for code in expected_codes if code not in ids]
    if missing:
        sys.exit(f"{table} is missing the codes {missing}. Add them before starting the program.")
    return ids


# =======================================================================
# SENSORS
# =======================================================================
def measure_distance():
    """Distance from the sensor to the sea surface, in cm (None if the read fails)."""
    distance = distance_sensor.get_distance()
    if distance is not None:
        print(f"Distance: {distance:.2f} cm")
    return distance


def read_humidity_temperature():
    """Returns (humidity %, temperature C). Both are None if the DHT11 read fails."""
    humidity, temperature = dht_sensor.read()
    print(f"Humidity: {humidity} % | Temp: {temperature} C")
    return humidity, temperature


def declare_flag(distance_cm):
    """Decide the flag from the distance to the sea."""
    if distance_cm <= RED_FLAG_DISTANCE_CM:
        return Flag.RED
    if distance_cm <= YELLOW_FLAG_DISTANCE_CM:
        return Flag.YELLOW
    return Flag.GREEN


# =======================================================================
# ACTUATORS
# =======================================================================
def lcd_show(line1, line2=""):
    """Write two lines (16 chars max each) on the LCD. Returns the text shown."""
    line1, line2 = line1[:16], line2[:16]
    lcd.clear()
    time.sleep(0.005)           # Allow enough time for the screen to clear properly, without cutting off words from other text
    lcd.setCursor(0, 0)
    lcd.write(line1.ljust(16))
    lcd.setCursor(1, 0)
    lcd.write(line2.ljust(16))
    return f"{line1} / {line2}"


def status_lines(flag, temp, hum):
    """Normal LCD screen: current flag + temperature and humidity."""
    t = "--" if temp is None else f"{temp:.0f}"
    h = "--" if hum is None else f"{hum:.0f}"
    return f"FLAG: {flag.value}", f"Temp:{t}C Hum:{h}%"


def show_swimmer_alert(flag):
    """Two-screen warning shown when someone is detected in the water under a red flag."""
    text1 = lcd_show("NOTICE: SWIMMERS", f"FLAG: {flag.value}")
    time.sleep(ALERT_MESSAGE_PAUSE_S)  # give people time to read the first screen
    text2 = lcd_show("DANGER! LEAVE", "THE WATER NOW")
    return f"{text1} // {text2}"


def stop_program(sig, frame):
    print("Stopping measurements...")
    buzzer.write(0)
    lcd.clear()
    servo.setAngle(0)
    log_ingestion("INFO", "Program stopped")
    print("MEASUREMENT STOPPED")
    sys.exit(0)


signal.signal(signal.SIGINT, stop_program)
signal.signal(signal.SIGTERM, stop_program)  # e.g. when stopped by systemd


# =======================================================================
# MAIN LOOP
# =======================================================================
def main():
    sensor_ids = load_ids("dim_sensors", SENSOR_CODES)
    actuator_ids = load_ids("dim_actuators", ACTUATOR_CODES)
    log_ingestion("INFO", "Program started")

    current_flag = None      # flag currently raised on the servo
    last_measure = 0         # time of the last distance/temp/humidity sample
    last_status = None       # last normal LCD screen drawn (to redraw only on change)
    temp = hum = None        # last known good values (shown on the LCD)

    while True:
        try:
            loop_start = time.time()
            timestamp = datetime.now(timezone.utc).isoformat()  # one timestamp for the whole cycle
            readings = []    # [(sensor code, value)]
            events = []      # [dict(actuator code, value, lcd_text, duration_ms)]
            buzz = False
            alert = False
            pir_value = None

            # ---- 1) Periodic sampling: distance, temperature, humidity -------------
            if loop_start - last_measure >= MEASURE_INTERVAL_S:
                last_measure = loop_start

                distance_cm = measure_distance()
                if distance_cm is None:
                    log_ingestion("WARNING", "Ultrasonic sensor returned no distance")
                else:
                    readings.append(("distance_cm", distance_cm))
                    new_flag = declare_flag(distance_cm)
                    if new_flag != current_flag:
                        current_flag = new_flag
                        servo.setAngle(SERVO_ANGLES[new_flag])
                        events.append({"code": "servo", "value": SERVO_ANGLES[new_flag]})
                        if new_flag == Flag.RED:
                            buzz = True  # short beep when the red flag is raised

                new_hum, new_temp = read_humidity_temperature()
                if new_hum is None or new_temp is None:
                    log_ingestion("WARNING", "DHT11 read failed")
                else:
                    hum, temp = new_hum, new_temp
                    readings.append(("temp_c", temp))
                    readings.append(("humidity_pct", hum))

            if current_flag is None:  # no valid distance yet -> no flag to show
                time.sleep(LOOP_INTERVAL_S)
                continue

            # ---- 2) Swimmer detection (only while the flag is RED) -------------------
            if current_flag == Flag.RED:
                pir_value = int(motion_sensor.read())
                readings.append(("pir_detected", pir_value))
                if pir_value == 1:
                    alert = True
                    buzz = True

            # ---- 3) Buzzer (switched on first so it sounds during the LCD alert) ----
            buzzer.write(1 if buzz else 0)
            if buzz:
                buzz_ms = int((LOOP_INTERVAL_S + (ALERT_MESSAGE_PAUSE_S if alert else 0)) * 1000)
                events.append({"code": "buzzer", "value": buzz_ms, "duration_ms": buzz_ms})

            # ---- 4) LCD --------------------------------------------------------------
            if alert:
                text = show_swimmer_alert(current_flag)
                events.append({"code": "lcd", "lcd_text": text})
                last_status = None  # force the normal screen to come back afterwards
            else:
                lines = status_lines(current_flag, temp, hum)
                if lines != last_status:  # redraw (and log) only when the screen changes
                    text = lcd_show(*lines)
                    last_status = lines
                    events.append({"code": "lcd", "lcd_text": text})

            # ---- 5) Upload (long format: one row per sensor / actuator) -------------
            flag_id = FLAG_IDS[current_flag]

            reading_rows = [
                {
                    "measured_at": timestamp,
                    "sensor_id": sensor_ids[code],
                    "value": float(value),
                    "flag_id": flag_id,
                }
                for code, value in readings
            ]
            insert_rows("fact_readings", reading_rows)

            event_rows = [
                {   # every row has the same keys (required by PostgREST bulk inserts)
                    "executed_at": timestamp,
                    "actuator_id": actuator_ids[ev["code"]],
                    "flag_id": flag_id,
                    "value": ev.get("value"),
                    "lcd_text": ev.get("lcd_text"),
                    "duration_ms": ev.get("duration_ms"),
                }
                for ev in events
            ]
            insert_rows("fact_actuator_event", event_rows)

            time.sleep(LOOP_INTERVAL_S)

        except Exception as e:  # keep the station running on transient errors
            print(f"Main loop error: {e}", flush=True)
            log_ingestion("ERROR", f"Main loop error: {e}")
            time.sleep(LOOP_INTERVAL_S)


if __name__ == "__main__":
    main()