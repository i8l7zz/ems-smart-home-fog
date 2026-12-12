"""
FastAPI Backend Server for Smart Home Energy Management System Using Fog Computing.

Provides:
  - Live Dataset Replay state (step, jump to peak, switch house, toggle Fog vs Cloud-Only,
    simulate internet outage, manual appliance override, adjust threshold)
  - 24-Hour A/B Benchmark API + CSV export for the graduation report
  - SQLite run history
  - Static frontend hosting (serves frontend/ directory directly from Python — zero Node setup for teammates!)
"""

from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.benchmark import BenchmarkConfig, benchmark_to_csv, run_24h_benchmark
from backend.cloud_sim import CloudOnlyEMSSimulator
from backend.config import EMSConfig, HOUSE_SPECS
from backend.data_loader import DatasetRow, find_peak_index, load_house_dataset
from backend.database import init_db, list_benchmark_runs, save_benchmark_run
from backend.fog_ems import FogEMSEngine

app = FastAPI(
    title="Smart Home EMS Using Fog Computing",
    description="PSAU CS Graduation Project 2 — Fog vs. Cloud-Only Home Energy Management Simulator",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# === [1] IN-MEMORY LIVE REPLAY SESSION MANAGER (OOP State Controller) ===
# Coordinates the active REFIT dataset, FogEMSEngine, CloudOnlyEMSSimulator, and dashboard history.
class LiveSessionState:
    """In-memory replay state for interactive live demonstrations."""

    def __init__(self) -> None:
        self.house_id = "house_1"
        self.mode = "fog"  # "fog" or "cloud"
        self.internet_online = True
        self.config = EMSConfig()
        self.rows: List[DatasetRow] = []
        self.is_real_refit = False
        self.dataset_file = ""
        self.cursor = 0
        self.fog_engine: Optional[FogEMSEngine] = None
        self.cloud_engine: Optional[CloudOnlyEMSSimulator] = None
        self.history: List[dict] = []
        self.total_wan_bytes = 0
        self.total_saved_wh = 0.0
        self.load_house("house_1")

    def load_house(self, house_id: str) -> None:
        if house_id not in HOUSE_SPECS:
            raise ValueError(f"Unsupported house_id: {house_id}")
        self.house_id = house_id
        self.rows, self.is_real_refit, self.dataset_file = load_house_dataset(house_id)
        specs = HOUSE_SPECS[house_id]
        self.fog_engine = FogEMSEngine(specs=specs, config=self.config, seed=42)
        self.cloud_engine = CloudOnlyEMSSimulator(specs=specs, config=self.config, seed=99)
        self.cursor = find_peak_index(self.rows)  # Start near active period for immediate visual clarity
        self.history = []
        self.total_wan_bytes = 0
        self.total_saved_wh = 0.0

    def step(self, ticks: int = 1) -> dict:
        if not self.rows:
            raise RuntimeError("Dataset is empty.")
        engine = self.fog_engine if self.mode == "fog" else self.cloud_engine
        last_payload = None

        for _ in range(max(1, min(ticks, 60))):
            row = self.rows[self.cursor]
            decision = engine.process_tick(
                timestamp=row.timestamp,
                hour=row.hour,
                raw_aggregate=row.aggregate_w,
                raw_appliances=row.appliances,
                internet_online=self.internet_online,
            )
            self.total_wan_bytes += decision.wan_bytes_sent
            self.total_saved_wh += decision.saved_w / 60.0

            payload = asdict(decision)
            payload["cursor"] = self.cursor
            payload["total_rows"] = len(self.rows)
            payload["house_id"] = self.house_id
            payload["dataset_file"] = self.dataset_file
            payload["is_real_refit"] = self.is_real_refit
            payload["threshold_w"] = self.config.upper_threshold_w
            payload["lower_threshold_w"] = self.config.lower_threshold_w
            payload["cumulative_wan_kb"] = round(self.total_wan_bytes / 1024.0, 2)
            payload["cumulative_saved_kwh"] = round(self.total_saved_wh / 1000.0, 3)

            self.history.append(
                {
                    "timestamp": decision.timestamp[11:16],
                    "baseline_w": decision.baseline_total_w,
                    "managed_w": decision.managed_total_w,
                    "latency_ms": decision.latency_ms,
                    "mode": decision.mode,
                    "online": decision.internet_online,
                }
            )
            if len(self.history) > 90:
                self.history = self.history[-90:]

            self.cursor = (self.cursor + 1) % len(self.rows)
            last_payload = payload

        last_payload["history"] = self.history
        return last_payload


session = LiveSessionState()
init_db()


# === [2] PYDANTIC REQUEST SCHEMAS (Automatic Input Validation for REST API) ===
class ControlUpdate(BaseModel):
    mode: Optional[str] = Field(default=None, pattern="^(fog|cloud)$")
    internet_online: Optional[bool] = None
    house_id: Optional[str] = Field(default=None, pattern="^(house_1|house_2)$")
    upper_threshold_w: Optional[float] = Field(default=None, ge=1500.0, le=8000.0)
    lower_threshold_w: Optional[float] = Field(default=None, ge=1000.0, le=7500.0)
    tou_defer_peak_deferrables: Optional[bool] = None


class ManualOverrideRequest(BaseModel):
    column: str
    turn_off: bool


class BenchmarkRequest(BaseModel):
    house_id: str = Field(default="house_1", pattern="^(house_1|house_2)$")
    upper_threshold_w: float = Field(default=3000.0, ge=1500.0, le=8000.0)
    lower_threshold_w: float = Field(default=2500.0, ge=1000.0, le=7500.0)
    outage_start_hour: int = Field(default=13, ge=0, le=23)
    outage_end_hour: int = Field(default=15, ge=0, le=24)
    tou_defer_peak_deferrables: bool = True


# === [3] LIVE MONITOR REST API ENDPOINTS ===
@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "house_id": session.house_id,
        "dataset_file": session.dataset_file,
        "is_real_refit": session.is_real_refit,
        "total_minutes": len(session.rows),
    }


@app.get("/api/live/step")
def live_step(ticks: int = Query(default=1, ge=1, le=60)) -> dict:
    return session.step(ticks=ticks)


@app.post("/api/live/control")
def update_control(body: ControlUpdate) -> dict:
    if body.house_id and body.house_id != session.house_id:
        session.load_house(body.house_id)
    if body.mode:
        session.mode = body.mode
    if body.internet_online is not None:
        session.internet_online = body.internet_online
    if body.upper_threshold_w is not None:
        session.config.upper_threshold_w = body.upper_threshold_w
    if body.lower_threshold_w is not None:
        session.config.lower_threshold_w = min(body.lower_threshold_w, session.config.upper_threshold_w - 200.0)
    if body.tou_defer_peak_deferrables is not None:
        session.config.tou_defer_peak_deferrables = body.tou_defer_peak_deferrables

    return {
        "mode": session.mode,
        "internet_online": session.internet_online,
        "house_id": session.house_id,
        "upper_threshold_w": session.config.upper_threshold_w,
        "lower_threshold_w": session.config.lower_threshold_w,
        "tou_defer_peak_deferrables": session.config.tou_defer_peak_deferrables,
    }


@app.post("/api/live/jump")
def jump_to(target: str = Query(default="peak", pattern="^(peak|midnight|morning|evening)$")) -> dict:
    if target == "peak":
        session.cursor = find_peak_index(session.rows)
    elif target == "midnight":
        session.cursor = 0
    elif target == "morning":
        session.cursor = min(len(session.rows) - 1, 7 * 60)
    elif target == "evening":
        session.cursor = min(len(session.rows) - 1, 19 * 60)

    session.fog_engine.reset()
    session.cloud_engine.reset()
    session.history = []
    return session.step(ticks=1)


@app.post("/api/live/override")
def manual_override(body: ManualOverrideRequest) -> dict:
    if body.column not in {s.column for s in HOUSE_SPECS[session.house_id]}:
        raise HTTPException(status_code=400, detail=f"Unknown appliance column: {body.column}")
    session.fog_engine.set_manual_override(body.column, body.turn_off)
    session.cloud_engine.set_manual_override(body.column, body.turn_off)
    return {"column": body.column, "turn_off": body.turn_off}


# === [4] 24-HOUR BENCHMARK, CSV EXPORT & SQLITE HISTORY ENDPOINTS ===
@app.post("/api/benchmark/run")
def api_run_benchmark(body: BenchmarkRequest) -> dict:
    cfg = BenchmarkConfig(
        house_id=body.house_id,
        upper_threshold_w=body.upper_threshold_w,
        lower_threshold_w=min(body.lower_threshold_w, body.upper_threshold_w - 200.0),
        outage_start_hour=body.outage_start_hour,
        outage_end_hour=body.outage_end_hour,
        tou_defer_peak_deferrables=body.tou_defer_peak_deferrables,
    )
    result = run_24h_benchmark(cfg)
    run_id = save_benchmark_run(result)
    result["run_id"] = run_id
    return result


@app.get("/api/benchmark/export.csv", response_class=PlainTextResponse)
def api_export_benchmark_csv(
    house_id: str = Query(default="house_1", pattern="^(house_1|house_2)$"),
    upper_threshold_w: float = Query(default=3000.0, ge=1500.0, le=8000.0),
    outage_start_hour: int = Query(default=13, ge=0, le=23),
    outage_end_hour: int = Query(default=15, ge=0, le=24),
) -> PlainTextResponse:
    result = run_24h_benchmark(
        BenchmarkConfig(
            house_id=house_id,
            upper_threshold_w=upper_threshold_w,
            lower_threshold_w=upper_threshold_w - 500.0,
            outage_start_hour=outage_start_hour,
            outage_end_hour=outage_end_hour,
        )
    )
    csv_text = benchmark_to_csv(result)
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="fog_ems_benchmark_{house_id}.csv"'},
    )


@app.get("/api/benchmark/history")
def api_benchmark_history() -> dict:
    return {"runs": list_benchmark_runs(limit=10)}


# === [5] STATIC FRONTEND HOSTING (Serves frontend/index.html & assets at http://127.0.0.1:8000) ===
# Serve frontend assets when built in Phase 2
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def serve_index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))
