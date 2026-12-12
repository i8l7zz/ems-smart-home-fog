# FogEMS — Smart Home Energy Management Using Fog Computing

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20API-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Embedded%20DB-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/pytest-7%2F7%20passing-0D6E52?logo=pytest&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue)

**FogEMS** is a full-stack, three-tier **Smart Home Energy Management System (HEMS)** that moves real-time load control from distant Cloud servers to a **Local Fog Computing Node** inside the home network. Evaluated on real residential appliance telemetry from the **REFIT Electrical Load Measurements** dataset, FogEMS quantitatively compares **Local Fog Control** against an identical **Cloud-Only Architecture** across latency, WAN bandwidth, overload protection, electricity cost, privacy, and internet-outage resilience.

---

## Live Telemetry & Benchmark Console

### 1. Real-Time Fog Monitor & Virtual Appliance Actuators
Replay real 1-minute REFIT household telemetry, switch live between **Fog Node** and **Cloud-Only**, toggle simulated **Internet Outages**, adjust peak safety thresholds (`2000–5000 W`), and verify that `Critical` appliances (Fridge, Freezers) remain permanently `LOCKED`.

![FogEMS Live Telemetry Console](docs/figures/fig_6_1_live_monitor.png)

### 2. Controlled 24-Hour A/B Benchmark (Fog Node vs. Cloud-Only)
Execute a deterministic 1,440-minute benchmark across **REFIT House 1** and **REFIT House 2** with configurable WAN outage windows (`13:00–15:00`, `12:00–16:00`, `19:00–21:00`, or `No Outage`) and one-click CSV export.

![FogEMS 24-Hour Benchmark View](docs/figures/fig_6_2_benchmark.png)

---

## Three-Tier System Architecture

```mermaid
flowchart LR
    subgraph Home["Tier 1 · Smart Home (IoT Layer)"]
        P["9 Smart Plugs + Whole-Home Meter\n(Real REFIT 1-Min Telemetry)"]
        C["Critical Loads (LOCKED)\nFridge · Freezers"]
        F["Flexible Loads\nDryer · Washer · Dishwasher · Heater"]
    end

    subgraph Fog["Tier 2 · Local Fog Node (Home LAN · ~9 ms)"]
        DSM["Demand-Side Management Engine\nPriority Shedding · ToU Deferral"]
        STAB["Stability Safeguards\n2-Min Persistence · 2500–3000 W Hysteresis"]
        AGG["Local Aggregation & Offline Buffer\n1 Anonymized Summary / 10 Min (220 B)"]
    end

    subgraph Cloud["Tier 3 · Remote Cloud (WAN · ~261 ms)"]
        STORE["Long-Term Storage & SQLite History\nCompact Summaries Only (Privacy Preserved)"]
        COMP["Cloud-Only Comparator\nIdentical Rules over WAN for Fair A/B Benchmark"]
    end

    P -->|"Home LAN"| DSM
    DSM --> STAB --> AGG
    STAB -->|"Instant Control"| F
    AGG -->|"Periodic Summaries (30.94 KB/day)"| STORE
    P -.->|"Cloud-Only Mode (825 KB/day Raw)"| COMP
```

---

## Verified 24-Hour Benchmark Results

Evaluated on real preprocessed **REFIT** residential datasets (**Threshold:** `3000 W` upper / `2500 W` hysteresis restore, **Persistence:** `2 min`, **Simulated WAN Outage:** `13:00–15:00`, **Reproducible Fixed Seeds:** `42` / `99`):

| Metric | REFIT House 1 (`2014-03-07`) — Fog vs. Cloud | REFIT House 2 (`2014-09-20`) — Fog vs. Cloud | Fog Advantage |
| :--- | :---: | :---: | :--- |
| **Average Response Latency** | **`9.03 ms`** vs. `260.58 ms` | **`9.03 ms`** vs. `260.58 ms` | **96.5% faster** response |
| **95th Percentile Latency (`P95`)** | **`13.48 ms`** vs. `362.00 ms` | **`13.48 ms`** vs. `362.00 ms` | Eliminates WAN jitter spikes |
| **Daily WAN Traffic (24h)** | **`30.94 KB`** vs. `825.00 KB` | **`30.94 KB`** vs. `825.00 KB` | **96.2% bandwidth saved** |
| **Offline Availability (`13:00–15:00`)** | **`100.0%`** vs. `0.0%` | **`100.0%`** vs. `0.0%` | Complete outage autonomy |
| **Overload Duration (`> 3000 W`)** | `43 min` → **`12 min`** (`-72.1%`) | `23 min` → **`10 min`** vs. `12 min` Cloud | **56.5%–72.1% fewer overloads** |
| **Daily Electricity Cost (ToU)** | `2.49` → **`2.30 SAR`** (`-7.9%`) | `2.80` → **`2.60 SAR`** vs. `2.63 SAR` Cloud | **7.1%–7.9% bill savings** |
| **Raw Appliance Privacy** | **Protected (Local LAN)** vs. Exposed | **Protected (Local LAN)** vs. Exposed | No per-appliance cloud leakage |

---

## Key Engineering Features

- **Deterministic `O(n)` Fog Control Loop (`backend/fog_ems.py`):**
  - **Priority-Based Load Shedding:** Permanently locks `Critical` loads (`shed_order = 0`), sheds `Deferrable` loads first, and scales `Adjustable` loads into `ECO` mode before shedding.
  - **Time-of-Use (ToU) Peak Deferral:** Automatically defers active `Deferrable` appliances during high-tariff afternoon peak hours (`12:00–17:59`, `0.36 SAR/kWh` vs. `0.18 SAR/kWh` off-peak).
  - **2-Tick Persistence Filter:** Ignores single-minute transient inrush spikes (e.g., fridge compressor startup) to prevent false load shedding.
  - **Hysteresis Deadband (`2500–3000 W`):** Prevents rapid ON/OFF appliance chattering by restoring shed loads only once total demand drops safely below `2500 W`.
  - **Local Data Aggregation & Store-and-Forward:** Compresses 10-minute telemetry windows into a single anonymized `220 B` summary packet and buffers summaries locally during WAN outages.
- **Fair OOP Composition Comparator (`backend/cloud_sim.py`):** Embeds the exact same `FogEMSEngine` instance inside `CloudOnlyEMSSimulator`, isolating architectural network trade-offs (WAN RTT, congestion jitter, `640 B` raw per-minute streaming, and outage suspension).
- **Zero-Dependency Local Stack:** Python + FastAPI + Pydantic validation + parameterized SQLite queries (`SQL Injection` safe) + high-contrast Vanilla JS / `Chart.js` frontend served directly on port `8000` (zero Node.js setup required).

---

## Quick Start

### Option 1: Windows One-Click Launch
Double-click **`start.bat`** — it automatically creates `.venv`, installs dependencies, starts the FastAPI server, and opens **`http://127.0.0.1:8000`** in your browser.

### Option 2: Cross-Platform (Windows / macOS / Linux)
```bash
git clone https://github.com/i8l7zz/ems-smart-home-fog.git
cd ems-smart-home-fog
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Then open **`http://127.0.0.1:8000`** in your browser.

---

## Automated Verification Tests

Run the `pytest` unit and integration suite (`TC-01` through `TC-07`):
```bash
pytest -v
```
Tests verify persistence filtering, critical-appliance protection, hysteresis stabilization, offline Fog vs. Cloud resilience, 24-hour real REFIT House 1 & House 2 benchmarks, and all FastAPI REST endpoints.

---

## Project Structure

```text
ems-smart-home-fog/
├── backend/
│   ├── config.py          # Priority enums, REFIT House 1 & 2 specs, ToU tariffs & network params
│   ├── data_loader.py     # Real REFIT 1-minute CSV loader & peak ramp-up locator
│   ├── fog_ems.py         # Core stateful Fog Node EMS engine (O(n) DSM rules + aggregation)
│   ├── cloud_sim.py       # Fair Cloud-Only comparator (OOP composition + WAN RTT/outage model)
│   ├── benchmark.py       # Deterministic 24-hour (1,440-tick) A/B benchmark & CSV exporter
│   ├── database.py        # Embedded SQLite persistence (parameterized queries)
│   └── main.py            # FastAPI REST endpoints, Pydantic schemas & static console host
├── frontend/
│   ├── index.html         # High-contrast Live Monitor & 24-Hour Benchmark console
│   ├── styles.css         # Industrial SCADA telemetry UI styling
│   └── app.js             # Real-time Chart.js visualizations & REST API integration
├── data/
│   ├── house_1_24h.csv    # Preprocessed real REFIT House 1 (2014-03-07, 1,440 mins)
│   ├── house_2_24h.csv    # Preprocessed real REFIT House 2 (2014-09-20, 1,440 mins)
│   └── benchmark_*.csv    # Exported quantitative benchmark tables
├── scripts/
│   └── prepare_refit.py   # Reproducible 8-sec -> 1-min preprocessor for raw Kaggle REFIT CSVs
├── tests/
│   └── test_ems.py        # 7 automated pytest unit & integration tests
├── docs/figures/          # Dashboard screenshots embedded in README
├── requirements.txt
├── start.bat
└── LICENSE
```

### Reproducing Preprocessing on Additional REFIT Homes (Optional)
Download any raw house CSV from Kaggle (`kyleahmurphy/uk-electrical-load`), place it in `data/`, and run:
```bash
python scripts/prepare_refit.py data/House_1.csv --house house_1 --date YYYY-MM-DD
```

---

## Project Team & Acknowledgments

Developed as a BSc Computer Science Graduation Project at **Prince Sattam Bin Abdulaziz University (PSAU)** — College of Computer Engineering and Sciences, Department of Computer Sciences.

- **Team:** Abdulrahman Ibrahim Alhumaid · Eisa Alsaalim · Abdulrahman Bader Al-Mutrafi
- **Supervisor:** Dr. Abdulelah Alwabel
- **Dataset Credit:** REFIT Electrical Load Measurements — Murray, Stankovic & Stankovic (*Nature Scientific Data*, 2017).
