"""
REFIT Dataset Loader.

Loads 1-minute resampled REFIT CSV files (Time, Unix, Aggregate, Appliance1..Appliance9).
Supports:
  - Real preprocessed REFIT files in data/house_1_24h.csv and data/house_2_24h.csv
  - Automatic fallback sample (data/house_1_sample_24h.csv) matching the exact REFIT schema
    so the system runs out-of-the-box before the user drops in the raw Kaggle House_1.csv.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple
import csv
import math
import random

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
APPLIANCE_COLS = [f"Appliance{i}" for i in range(1, 10)]


# === [1] DATASET ROW MODEL (1-Minute REFIT Reading) ===
@dataclass
class DatasetRow:
    index: int
    timestamp: str
    hour: int
    minute: int
    aggregate_w: float
    appliances: Dict[str, float]


def generate_refit_sample_csv(path: Path, house_id: str = "house_1") -> Path:
    """
    Create a deterministic 24-hour (1440-minute) sample CSV using the exact REFIT House_1/House_2
    column schema and realistic UK residential appliance profiles (Fridge/Freezer compressor cycles,
    Washing Machine, Tumble Dryer, Dishwasher, Electric Heater, TV, Computer) with real peak overlaps.
    Clearly labeled as sample until replaced by real Kaggle REFIT House_1.csv via scripts/prepare_refit.py.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(101 if house_id == "house_1" else 202)
    start_dt = datetime(2014, 11, 15, 0, 0, 0) if house_id == "house_1" else datetime(2014, 12, 3, 0, 0, 0)

    fieldnames = ["Time", "Unix", "Aggregate"] + APPLIANCE_COLS
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for m in range(1440):
            dt = start_dt + timedelta(minutes=m)
            hour = dt.hour
            unix_ts = int(dt.timestamp())

            # Compressor cycling for Fridge/Freezers (Critical loads)
            app1 = 110.0 + rng.uniform(-8, 8) if (m % 35) < 12 else 4.0
            app2 = 145.0 + rng.uniform(-10, 10) if ((m + 10) % 45) < 14 else 2.0
            app3 = 125.0 + rng.uniform(-8, 8) if ((m + 22) % 40) < 11 else 2.0

            # Brief transient compressor startup spike test (single minute at 03:15)
            if m == 195:
                app1 = 850.0

            if house_id == "house_1":
                # Appliance4: Tumble Dryer (~2100W) runs 13:10-14:25 and 19:20-20:15
                app4 = 2080.0 + rng.uniform(-60, 60) if (790 <= m <= 865 or 1160 <= m <= 1215) else 0.0
                # Appliance5: Washing Machine (~1950W heating + ~350W spin) runs 12:30-13:45
                if 750 <= m <= 795:
                    app5 = 1920.0 + rng.uniform(-50, 50)
                elif 795 < m <= 825:
                    app5 = 380.0 + rng.uniform(-30, 30)
                else:
                    app5 = 0.0
                # Appliance6: Dishwasher (~2150W heating cycles) runs 13:40-14:50 and 20:00-21:00
                if (820 <= m <= 855) or (870 <= m <= 890) or (1200 <= m <= 1240):
                    app6 = 2120.0 + rng.uniform(-55, 55)
                elif (855 < m < 870) or (1240 < m <= 1260):
                    app6 = 140.0 + rng.uniform(-15, 15)
                else:
                    app6 = 0.0
                # Appliance7: Computer Site
                app7 = 185.0 + rng.uniform(-15, 15) if (9 <= hour < 23) else 12.0
                # Appliance8: Television Site
                app8 = 160.0 + rng.uniform(-12, 12) if (17 <= hour < 23) else 8.0
                # Appliance9: Electric Heater (~1450W) during cold afternoon/evening
                app9 = 1450.0 + rng.uniform(-40, 40) if (13 <= hour < 16 or 19 <= hour < 22) else 0.0
            else:
                # House 2 profile (Washing Machine=App2, Dishwasher=App3, Kettle=App8, TV=App4)
                app2 = 1950.0 + rng.uniform(-50, 50) if (810 <= m <= 875) else 0.0
                app3 = 2050.0 + rng.uniform(-50, 50) if (830 <= m <= 900 or 1180 <= m <= 1235) else 0.0
                app4 = 140.0 + rng.uniform(-10, 10) if (18 <= hour < 23) else 5.0
                app5 = 1150.0 + rng.uniform(-40, 40) if (740 <= m <= 750 or 1155 <= m <= 1165) else 0.0
                app6 = 950.0 + rng.uniform(-30, 30) if (465 <= m <= 472) else 0.0
                app7 = 90.0 + rng.uniform(-8, 8) if (16 <= hour < 22) else 4.0
                app8 = 2300.0 + rng.uniform(-60, 60) if (460 <= m <= 466 or 840 <= m <= 846 or 1190 <= m <= 1196) else 0.0
                app9 = 120.0 + rng.uniform(-10, 10) if (12 <= hour < 17) else 0.0

            # Background unmonitored house load (lighting, standby, etc.)
            bg_load = 180.0 + 140.0 * max(0.0, math.sin((hour - 6) * math.pi / 16)) + rng.uniform(-15, 15)
            apps = [app1, app2, app3, app4, app5, app6, app7, app8, app9]
            aggregate = round(sum(apps) + max(40.0, bg_load), 2)

            row = {
                "Time": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "Unix": unix_ts,
                "Aggregate": aggregate,
            }
            for idx, val in enumerate(apps, start=1):
                row[f"Appliance{idx}"] = round(max(0.0, val), 2)
            writer.writerow(row)

    return path


# === [2] DATASET FILE RESOLVER (Prefers Real REFIT CSVs) ===
def resolve_dataset_path(house_id: str = "house_1") -> Tuple[Path, bool]:
    """
    Find the dataset CSV for house_id.
    Returns (path, is_real_refit):
      - Prefers real preprocessed REFIT file: data/house_1_24h.csv
      - Falls back to auto-generated REFIT-schema sample: data/house_1_sample_24h.csv
    """
    real_path = DATA_DIR / f"{house_id}_24h.csv"
    if real_path.exists():
        return real_path, True

    sample_path = DATA_DIR / f"{house_id}_sample_24h.csv"
    if not sample_path.exists():
        generate_refit_sample_csv(sample_path, house_id=house_id)
    return sample_path, False


# === [3] CSV LOADER (Parses 1,440 1-Minute Rows into DatasetRow Objects) ===
def load_house_dataset(house_id: str = "house_1") -> Tuple[List[DatasetRow], bool, str]:
    """Load all rows from the resolved 24-hour CSV for the requested house."""
    path, is_real = resolve_dataset_path(house_id)
    rows: List[DatasetRow] = []

    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for idx, raw in enumerate(reader):
            ts_str = raw.get("Time") or raw.get("DateTime") or f"2014-11-15 {idx // 60:02d}:{idx % 60:02d}:00"
            try:
                dt = datetime.strptime(ts_str.strip()[:19], "%Y-%m-%d %H:%M:%S")
                hour, minute = dt.hour, dt.minute
            except ValueError:
                hour, minute = (idx // 60) % 24, idx % 60

            appliances = {col: float(raw.get(col, 0.0) or 0.0) for col in APPLIANCE_COLS}
            aggregate = float(raw.get("Aggregate", sum(appliances.values())) or 0.0)

            rows.append(
                DatasetRow(
                    index=idx,
                    timestamp=ts_str.strip(),
                    hour=hour,
                    minute=minute,
                    aggregate_w=round(aggregate, 2),
                    appliances=appliances,
                )
            )

    return rows, is_real, path.name


# === [4] PEAK FINDER (Locates Peak Ramp-Up for Live Demo 'Peak Hour' Button) ===
def find_peak_index(rows: List[DatasetRow]) -> int:
    """Return the index slightly before the highest aggregate load so live demos show the ramp-up."""
    if not rows:
        return 0
    peak_idx = max(range(len(rows)), key=lambda i: rows[i].aggregate_w)
    return max(0, peak_idx - 5)
