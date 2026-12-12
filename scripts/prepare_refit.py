"""
REFIT Raw CSV Preprocessor (Memory-Efficient Streaming — No Pandas Required).

Usage:
    py scripts/prepare_refit.py data/House_1.csv --house house_1
    py scripts/prepare_refit.py data/House_2.csv --house house_2

What it does:
  1. Streams a raw REFIT CSV (8-second intervals, often 200-500 MB) line by line.
  2. Resamples readings into clean 1-minute averages (standard in REFIT HEMS papers).
  3. Automatically selects the cleanest 24-hour day (1,400+ valid minutes) that has
     real peak loads (> 3000 W) and active deferrable appliances.
  4. Saves the compact ~100 KB file to data/house_1_24h.csv ready for instant replay.
"""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

APPLIANCE_COLS = [f"Appliance{i}" for i in range(1, 10)]
NUMERIC_COLS = ["Aggregate"] + APPLIANCE_COLS


def preprocess_refit(input_csv: Path, output_csv: Path, target_date: str | None = None) -> None:
    if not input_csv.exists():
        raise FileNotFoundError(f"Input file not found: {input_csv}")

    print(f"[1/3] Streaming and resampling {input_csv.name} into 1-minute averages...")
    minute_sums: dict[str, list[float]] = {}
    minute_counts: dict[str, int] = {}
    minute_unix: dict[str, int] = {}

    with input_csv.open("r", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        time_col = "Time" if "Time" in (reader.fieldnames or []) else (reader.fieldnames[0] if reader.fieldnames else "Time")
        for row in reader:
            ts = (row.get(time_col) or "").strip()
            if len(ts) < 16:
                continue
            minute_key = ts[:16] + ":00"  # YYYY-MM-DD HH:MM:00
            if target_date and not minute_key.startswith(target_date):
                continue

            if minute_key not in minute_sums:
                minute_sums[minute_key] = [0.0] * len(NUMERIC_COLS)
                minute_counts[minute_key] = 0
                try:
                    minute_unix[minute_key] = int(float(row.get("Unix", 0) or 0))
                except ValueError:
                    minute_unix[minute_key] = 0

            sums = minute_sums[minute_key]
            for i, col in enumerate(NUMERIC_COLS):
                try:
                    sums[i] += max(0.0, float(row.get(col, 0.0) or 0.0))
                except ValueError:
                    pass
            minute_counts[minute_key] += 1

    if not minute_sums:
        raise ValueError("No valid rows found in the input CSV.")

    print(f"[2/3] Grouping {len(minute_sums):,} resampled minutes by date to select best active peak day...")
    days: dict[str, list[str]] = defaultdict(list)
    for m_key in sorted(minute_sums.keys()):
        days[m_key[:10]].append(m_key)

    best_day = None
    best_score = -1.0

    for day, keys in days.items():
        if len(keys) < 1350 and not target_date:
            continue
        monitored_peak_mins = 0
        max_agg = 0.0
        max_monitored = 0.0
        unmonitored_spike_mins = 0

        for k in keys:
            cnt = minute_counts[k]
            sums = minute_sums[k]
            avg_agg = sums[0] / cnt
            avg_monitored = sum(sums[1:]) / cnt
            unmonitored = max(0.0, avg_agg - avg_monitored)

            if avg_agg > max_agg:
                max_agg = avg_agg
            if avg_monitored > max_monitored:
                max_monitored = avg_monitored
            if avg_monitored >= 2500.0 and avg_agg >= 3000.0:
                monitored_peak_mins += 1
            if unmonitored > 2500.0:
                unmonitored_spike_mins += 1

        # Prefer complete days where the 9 monitored smart plugs genuinely drive real peaks (>3000W)
        # and avoid days dominated by huge unmonitored hardwired loads (e.g. 9kW electric showers).
        if max_agg > 7000.0 and not target_date:
            continue
        score = (
            len(keys) * 0.2
            + monitored_peak_mins * 40.0
            + min(max_monitored, 5500.0) * 0.25
            - unmonitored_spike_mins * 30.0
        )
        if score > best_score:
            best_score = score
            best_day = day

    if not best_day:
        # Fallback to the day with the most minutes
        best_day = max(days.keys(), key=lambda d: len(days[d]))

    selected_keys = days[best_day]
    output_csv.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = ["Time", "Unix"] + NUMERIC_COLS
    max_w = 0.0
    with output_csv.open("w", newline="", encoding="utf-8") as out_f:
        writer = csv.DictWriter(out_f, fieldnames=fieldnames)
        writer.writeheader()
        for k in selected_keys:
            cnt = minute_counts[k]
            sums = minute_sums[k]
            avg_agg = round(sums[0] / cnt, 2)
            max_w = max(max_w, avg_agg)
            out_row = {"Time": k, "Unix": minute_unix[k], "Aggregate": avg_agg}
            for i, col in enumerate(APPLIANCE_COLS, start=1):
                out_row[col] = round(sums[i] / cnt, 2)
            writer.writerow(out_row)

    print(f"[3/3] Done! Saved {len(selected_keys)} minutes from {best_day} (Peak: {max_w:.1f} W) -> {output_csv}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Preprocess raw REFIT House CSV to a compact 24h 1-min dataset.")
    parser.add_argument("input_csv", type=Path, help="Path to raw Kaggle REFIT House_1.csv or House_2.csv")
    parser.add_argument("--house", default="house_1", choices=["house_1", "house_2"], help="Target house ID")
    parser.add_argument("--date", default=None, help="Optional specific date YYYY-MM-DD to extract")
    args = parser.parse_args()

    out_path = Path(__file__).resolve().parent.parent / "data" / f"{args.house}_24h.csv"
    preprocess_refit(args.input_csv, out_path, target_date=args.date)


if __name__ == "__main__":
    main()
