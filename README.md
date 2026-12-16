# rspi-PD 🏖️ — Red de Seguridad, prevención e Información para Playas de Donostia

> End-to-end IoT system that measures real beach conditions, decides which safety flag should be raised, warns beachgoers on site, and turns the data into dashboards for bathers and lifeguards.

**Course:** IoT Application Development 2026-2027 · **Group 3** · Final project
**Pipeline:** Sensors → Raspberry Pi → Supabase → Power BI

---

## 1. What is this project?

Beach safety controls are mostly manual: lifeguards read several independent instruments, interpret them, and change flags by hand. That is slow and error-prone, especially when people are in the water.

**rspi-PD** collects the data automatically at the beach, applies decision rules locally on a Raspberry Pi, and signals the result through physical actuators (LCD, buzzer, servo flag). Every reading and every actuator event is stored in the cloud and analysed in Power BI.

Main ideas:

- **Local decisions, cloud analytics.** The critical logic (flag, buzzer) runs on the Pi, so it keeps working if the connection drops. Storage and visualization live in the cloud.
- **Swimmer detection under red flag.** If the flag is red and the PIR sensor detects movement, the buzzer sounds.
- **Second data source.** An external weather/sea API is fetched periodically and stored for validation and comparison against our own sensors.

---

## 2. Architecture

```
┌──────────────┐     ┌────────────────────┐     ┌──────────────┐     ┌──────────┐
│   Sensors    │ ──► │   Raspberry Pi     │ ──► │   Supabase   │ ──► │ Power BI │
│ Ultrasonic   │     │ validate · decide  │     │ PostgreSQL   │     │ 2 pages  │
│ DHT11 · PIR  │     │ · act · upload     │     │ star schema  │     │          │
└──────────────┘     └─────────┬──────────┘     └──────▲───────┘     └──────────┘
                               │                       │
                     ┌─────────▼─────────┐     ┌───────┴────────┐
                     │ Actuators         │     │ external_fetch │ ◄── Weather / sea API
                     │ LCD · Buzzer ·    │     │ (second source)│
                     │ Servo flag        │     └────────────────┘
                     └───────────────────┘
```

### Hardware (Grove Base Kit for Raspberry Pi)

| Component | Role |
|---|---|
| Grove Ultrasonic Ranger | Distance to the sea surface → sea level / wave height estimate |
| Grove Temperature & Humidity (DHT11) | Air temperature and relative humidity |
| Grove Mini PIR Motion Sensor | Presence of people in the water |
| Grove 16x2 LCD | Shows the current flag and conditions |
| Grove Buzzer | Acoustic alert (red flag + movement) |
| Servo | Physical flag position (`servo_angle` per flag) |
| Raspberry Pi + Grove Base Hat | Gateway: reads, decides, acts, uploads |

### Flag logic

| Flag | Meaning |
|---|---|
| 🟢 Green | Safe conditions, swimming allowed |
| 🟡 Yellow | Moderate risk, keep water below the waist |
| 🔴 Red | Dangerous conditions, swimming forbidden |

Wave-height thresholds and servo angles for each flag are stored in `dim_flag`, so rules can be changed from the database without touching the code.

---

## 3. Repository structure

```
.
├── docs/            # Final project document (and supporting material)
├── pi/
│   └── main.py      # Raspberry Pi program: sensing, validation, decisions, actuators, upload
├── powerbi/
│   └── Dashboard_*.pbix   # Power BI report
├── supabase/
│   ├── external_fetch.py  # Fetches the external weather/sea API into Supabase
│   └── logs/              # Runtime logs of the fetch job
├── .gitignore
└── LICENSE
```

---

## 4. Database (Supabase)

Star schema with two fact tables and their dimensions:

| Table | Type | Description |
|---|---|---|
| `fact_readings` | Fact | Sensor readings: `measured_at`, `distance_cm`, `temp_c`, `humidity_pct`, `pir_detected`, `flag_id` |
| `fact_actuator_event` | Fact | Actuator activity: `executed_at`, `lcd_text`, `flag_id`, `servo_angle`, `buzz_ms`, `duration_ms` |
| `dim_flag` | Dimension | Flag name, colour, wave thresholds (min/max), servo angle |
| `dim_sensors` | Dimension | Sensor catalogue |
| `dim_actuators` | Dimension | Actuator catalogue |
| `dim_dateTime` | Dimension | Date/time with derived columns (year, quarter, month, ISO week, weekday, hour, day part, weekend flag) |
| `dim_weather` | Dimension | External API data: wave height, sea temperature, sea level, wind, humidity, air temperature |
| `ingestion_logs` | Log | Result of each ingestion job (`job`, `level`, `message`) |

Validation rules live in the database too (for example `distance_cm` restricted to a valid range, unique `measured_at`).

---

## 5. Configuration

### Requirements

- Raspberry Pi (Raspberry Pi OS) with the Grove Base Hat and the sensors/actuators above connected
- Python 3.9+
- A Supabase project with the tables above
- Power BI Desktop (Windows)

### Environment variables

Copy the template and fill in your own values:

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_KEY` | Key used by the Pi / fetch job to write data |
| `WEATHER_API_KEY` | Key of the external weather/sea API (if required) |


### Installation

```bash
git clone https://github.com/<your-user>/<your-repo>.git
cd <your-repo>
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # TODO: add requirements.txt
```

---

## 6. How to run

**1. Raspberry Pi program** (sensing → decision → actuators → Supabase):

```bash
python3 pi/main.py
```

**2. External data fetch** (second data source, writes into `dim_weather`):

```bash
python3 supabase/external_fetch.py
```

Its activity is written to `supabase/logs/` and to the `ingestion_logs` table. For continuous operation, schedule it (for example with `cron` or a `systemd` timer).

**3. Dashboard:** open `powerbi/Dashboard_*.pbix` in Power BI Desktop, update the Supabase/PostgreSQL credentials under *Transform data → Data source settings*, and refresh.

---

## 7. Power BI dashboards

| Page | Audience | Content |
|---|---|---|
| **Beach status** | Bathers | Current flag, conditions, temperature, humidity, recommendation |
| **Lifeguards** | Lifeguards | Wave height by hour, time under each flag, alerts, swimmer detections, heat map |

---

## 8. Ethics, security and limitations

- **Privacy:** the PIR sensor only detects movement; no cameras, images or personal data are collected.
- **Safety:** this is a decision-support prototype. It does not replace lifeguards, who remain responsible for the final decision on flags and rescues.
- **False positives / negatives:** the ultrasonic sensor can be disturbed by spray, objects or noise; the PIR cannot tell a swimmer from an animal. Readings are validated before being used.
- **Alert fatigue:** the buzzer is limited in duration to avoid noise pollution or public panic.
- **Secrets management:** credentials live in `.env` / `.keys`, excluded from version control.
- **Simulated data:** part of the historical dataset is simulated to complete the dashboards; it is identified as such in the report.

---

## 9. Documentation

The full project report (value proposition, devices and connections, database schema and rules, dashboard explanation and additional elements) is in [`docs/`](docs/).

---

## 10. License

Distributed under the terms of the [LICENSE](LICENSE) file.
