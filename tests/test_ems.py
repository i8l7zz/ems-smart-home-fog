"""
Automated Unit & Integration Tests for Smart Home Fog EMS.
Maps directly to Chapter 6 Test Cases (TC-01 through TC-07) in the GP2 Report.
"""

from fastapi.testclient import TestClient

from backend.benchmark import BenchmarkConfig, run_24h_benchmark
from backend.cloud_sim import CloudOnlyEMSSimulator
from backend.config import EMSConfig, REFIT_HOUSE_1_APPLIANCES
from backend.fog_ems import FogEMSEngine
from backend.main import app


def _make_apps(fridge=150, dryer=0, washer=0, dishwasher=0, heater=0):
    return {
        "Appliance1": fridge,
        "Appliance2": 120,
        "Appliance3": 100,
        "Appliance4": dryer,
        "Appliance5": washer,
        "Appliance6": dishwasher,
        "Appliance7": 150,
        "Appliance8": 120,
        "Appliance9": heater,
    }


def test_tc01_persistence_prevents_false_shedding_on_single_spike():
    """TC-01: A single transient spike (e.g., fridge compressor inrush) must NOT shed appliances."""
    cfg = EMSConfig(upper_threshold_w=3000.0, lower_threshold_w=2500.0, persistence_ticks=2, tou_defer_peak_deferrables=False)
    engine = FogEMSEngine(REFIT_HOUSE_1_APPLIANCES, cfg)

    # Tick 1: brief spike > 3000W
    apps = _make_apps(fridge=900, dryer=2000)
    d1 = engine.process_tick("2014-11-15 10:00:00", 10, 3400.0, apps)
    assert d1.overload_detected is True
    assert not any(a.status == "SHED" for a in d1.appliances), "Single transient spike should not shed"

    # Tick 2: returns to normal
    apps_normal = _make_apps(fridge=150, dryer=2000)
    d2 = engine.process_tick("2014-11-15 10:01:00", 10, 2650.0, apps_normal)
    assert d2.overload_detected is False
    assert not any(a.status == "SHED" for a in d2.appliances)


def test_tc02_sustained_overload_sheds_deferrable_protects_critical():
    """TC-02: Sustained overload sheds deferrable appliances first and NEVER sheds critical loads."""
    cfg = EMSConfig(upper_threshold_w=3000.0, lower_threshold_w=2500.0, persistence_ticks=2, tou_defer_peak_deferrables=False)
    engine = FogEMSEngine(REFIT_HOUSE_1_APPLIANCES, cfg)
    apps = _make_apps(fridge=150, dryer=2100, washer=1800)

    engine.process_tick("2014-11-15 10:00:00", 10, 4500.0, apps)
    d2 = engine.process_tick("2014-11-15 10:01:00", 10, 4500.0, apps)

    by_col = {a.column: a for a in d2.appliances}
    assert by_col["Appliance4"].status == "SHED", "Tumble Dryer (lowest priority) should be shed first"
    assert by_col["Appliance1"].status == "ON", "Fridge (critical) must NEVER be shed"
    assert by_col["Appliance2"].status == "ON", "Chest Freezer (critical) must NEVER be shed"
    assert d2.managed_total_w <= 3000.0


def test_tc03_hysteresis_prevents_rapid_cycling():
    """TC-03: Shed appliance stays off between lower (2500W) and upper (3000W) hysteresis band."""
    cfg = EMSConfig(upper_threshold_w=3000.0, lower_threshold_w=2500.0, persistence_ticks=2, tou_defer_peak_deferrables=False)
    engine = FogEMSEngine(REFIT_HOUSE_1_APPLIANCES, cfg)

    # Trigger shed
    apps_high = _make_apps(dryer=2000, washer=1500)
    engine.process_tick("2014-11-15 10:00:00", 10, 4100.0, apps_high)
    engine.process_tick("2014-11-15 10:01:00", 10, 4100.0, apps_high)
    assert "Appliance4" in engine.shed_columns

    # Drop managed load to 2700W (still above lower_threshold 2500W) -> must NOT restore yet
    apps_mid = _make_apps(dryer=2000, washer=2000)
    d_mid = engine.process_tick("2014-11-15 10:02:00", 10, 4700.0, apps_mid)
    assert "Appliance4" in engine.shed_columns
    assert d_mid.managed_total_w == 2700.0


def test_tc04_offline_resilience_fog_vs_cloud():
    """TC-04: During Internet outage, Fog stays 100% active while Cloud-Only fails."""
    cfg = EMSConfig(upper_threshold_w=3000.0, persistence_ticks=1, tou_defer_peak_deferrables=False)
    fog = FogEMSEngine(REFIT_HOUSE_1_APPLIANCES, cfg)
    cloud = CloudOnlyEMSSimulator(REFIT_HOUSE_1_APPLIANCES, cfg)
    apps = _make_apps(dryer=2100, washer=1800)

    fog_dec = fog.process_tick("2014-11-15 14:00:00", 14, 4500.0, apps, internet_online=False)
    cloud_dec = cloud.process_tick("2014-11-15 14:00:00", 14, 4500.0, apps, internet_online=False)

    assert fog_dec.ems_active is True
    assert fog_dec.managed_total_w <= 3000.0
    assert cloud_dec.ems_active is False
    assert cloud_dec.managed_total_w == 4500.0


def test_tc05_24h_benchmark_fog_beats_cloud_on_latency_bandwidth_offline():
    """TC-05: 24-hour benchmark on real REFIT House 1 confirms Fog outperforms Cloud."""
    res = run_24h_benchmark(BenchmarkConfig(house_id="house_1", outage_start_hour=13, outage_end_hour=15))

    assert res["is_real_refit"] is True
    assert res["fog"]["avg_latency_ms"] < 20.0
    assert res["cloud"]["avg_latency_ms"] > 150.0
    assert res["comparison"]["latency_reduction_pct"] > 90.0
    assert res["comparison"]["bandwidth_savings_pct"] > 80.0
    assert res["fog"]["offline_availability_pct"] == 100.0
    assert res["cloud"]["offline_availability_pct"] == 0.0
    assert res["fog"]["peak_load_w"] < res["baseline"]["peak_load_w"]


def test_tc06_multi_house_generalizability():
    """TC-06: Fog EMS generalizes cleanly to real REFIT House 2 without code changes."""
    res_h2 = run_24h_benchmark(BenchmarkConfig(house_id="house_2"))
    assert res_h2["is_real_refit"] is True
    assert res_h2["house_id"] == "house_2"
    assert res_h2["total_minutes"] == 1440
    assert res_h2["fog"]["peak_load_w"] <= res_h2["baseline"]["peak_load_w"]


def test_tc07_fastapi_endpoints():
    """TC-07: REST API endpoints respond cleanly for live dashboard and benchmark CSV export."""
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_step = client.get("/api/live/step?ticks=2")
    assert r_step.status_code == 200
    assert "appliances" in r_step.json()

    r_bench = client.post("/api/benchmark/run", json={"house_id": "house_1"})
    assert r_bench.status_code == 200
    assert r_bench.json()["comparison"]["bandwidth_savings_pct"] > 80.0

    r_csv = client.get("/api/benchmark/export.csv?house_id=house_1")
    assert r_csv.status_code == 200
    assert "Fog Node EMS" in r_csv.text

    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "FogEMS" in r_ui.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200

