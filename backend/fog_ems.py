"""
Fog Node Energy Management System (EMS) Engine.

Implements lightweight, deterministic, rule-based control inspired by:
  - Al Faruque & Vatanparvar (IEEE IoT Journal, 2016): Fog-based Energy Management-as-a-Service
  - Standard HEMS Demand-Side Management: Priority Load Shedding + Time-of-Use (ToU) Scheduling
Enhanced with:
  - Persistence Check (avoids false shedding on transient compressor/inrush spikes)
  - Hysteresis Band (upper/lower thresholds to prevent rapid ON/OFF cycling)
  - Local Data Aggregation & Privacy Filtering (reduces WAN bandwidth & hides raw appliance habits)
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional
import random

from backend.config import ApplianceSpec, EMSConfig, Priority, get_tou_tariff


# === [1] DATA MODELS FOR OUTPUT READINGS & TICK DECISIONS ===
# Structured immutable-style records returned every 1-minute simulation tick.
@dataclass
class ApplianceReading:
    column: str
    name: str
    priority: str
    baseline_w: float
    managed_w: float
    status: str  # "ON", "ECO", "SHED", "DEFERRED", "IDLE", "MANUAL_OFF"


@dataclass
class TickDecision:
    timestamp: str
    hour: int
    tariff_period: str
    tariff_rate_sar: float
    mode: str                         # "fog" or "cloud"
    internet_online: bool
    baseline_total_w: float
    managed_total_w: float
    saved_w: float
    overload_detected: bool
    ems_active: bool                  # False when Cloud-Only and internet is offline
    latency_ms: float
    wan_bytes_sent: int
    appliances: List[ApplianceReading]
    actions: List[str] = field(default_factory=list)
    cloud_summary_sent: bool = False


# === [2] MAIN FOG NODE ENGINE CLASS (OOP Stateful Controller) ===
class FogEMSEngine:
    """Stateful rule-based EMS running locally on a Fog Node."""

    def __init__(self, specs: List[ApplianceSpec], config: Optional[EMSConfig] = None, seed: int = 42):
        # Store house appliance specs and fast lookup dictionary by CSV column name
        self.specs = specs
        self.spec_by_col = {s.column: s for s in specs}
        # Pre-sort non-critical appliances by shed_order (1 = shed first; CRITICAL shed_order=0 excluded)
        self.shed_candidates = sorted(
            [s for s in specs if s.priority != Priority.CRITICAL and s.shed_order > 0],
            key=lambda s: s.shed_order,
        )
        self.config = config or EMSConfig()
        # Fixed-seed PRNG ensures reproducible LAN latency simulation (seed=42)
        self.rng = random.Random(seed)
        self.reset()

    def reset(self) -> None:
        """Reset all runtime counters, shed/eco sets, and offline summary buffer."""
        self.tick_count = 0
        self.consecutive_overload_ticks = 0     # Tracks consecutive minutes > upper_threshold_w
        self.shed_columns: set[str] = set()     # Appliances currently paused due to overload
        self.eco_columns: set[str] = set()      # Adjustable appliances currently in ECO reduction mode
        self.manual_off_columns: set[str] = set()  # Appliances manually cut by user in dashboard
        self.pending_summaries: List[dict] = [] # Store-and-Forward buffer for offline WAN summaries
        self._window_baseline_sum = 0.0         # Accumulator for 10-min baseline power average
        self._window_managed_sum = 0.0          # Accumulator for 10-min managed power average
        self._window_ticks = 0                  # Counts minutes inside current 10-min aggregation window

    def set_manual_override(self, column: str, turn_off: bool) -> None:
        """Allow user to manually cut or restore a non-critical appliance from the UI."""
        if turn_off:
            self.manual_off_columns.add(column)
        else:
            self.manual_off_columns.discard(column)

    # === [3] POWER RECALCULATION HELPER ===
    # Computes each appliance's managed power (ON / ECO / SHED / DEFERRED / MANUAL_OFF)
    # and subtracts total savings from the real REFIT house aggregate (preserving unmonitored circuits).
    def _compute_managed_power(
        self,
        raw_appliances: Dict[str, float],
        raw_aggregate: float,
        deferred_cols: set[str],
    ) -> tuple[float, List[ApplianceReading]]:
        """Apply current shed/eco/manual states to real REFIT baseline power readings."""
        total_reduction = 0.0
        readings: List[ApplianceReading] = []

        for spec in self.specs:
            base_w = max(0.0, float(raw_appliances.get(spec.column, 0.0)))
            managed_w = base_w

            if spec.column in self.manual_off_columns:
                managed_w = 0.0
                status = "MANUAL_OFF"
            elif spec.column in self.shed_columns:
                managed_w = 0.0
                status = "SHED"
            elif spec.column in deferred_cols:
                managed_w = 0.0
                status = "DEFERRED"
            elif spec.column in self.eco_columns and spec.eco_reduction > 0 and base_w > 10.0:
                managed_w = round(base_w * (1.0 - spec.eco_reduction), 2)
                status = "ECO"
            elif base_w > 10.0:
                status = "ON"
            else:
                status = "IDLE"

            total_reduction += (base_w - managed_w)
            readings.append(
                ApplianceReading(
                    column=spec.column,
                    name=spec.name,
                    priority=spec.priority.value,
                    baseline_w=round(base_w, 2),
                    managed_w=round(managed_w, 2),
                    status=status,
                )
            )

        # Preserve unmonitored house background load: Aggregate - sum(monitored)
        managed_total = max(0.0, round(raw_aggregate - total_reduction, 2))
        return managed_total, readings

    # === [4] CORE 1-MINUTE CONTROL LOOP (Executes all 5 Fog EMS mechanisms) ===
    def process_tick(
        self,
        timestamp: str,
        hour: int,
        raw_aggregate: float,
        raw_appliances: Dict[str, float],
        internet_online: bool = True,
    ) -> TickDecision:
        """Process one 1-minute reading locally on the Fog Node."""
        self.tick_count += 1
        tariff_period, tariff_rate = get_tou_tariff(hour)
        actions: List[str] = []

        # === [STEP 1] Time-of-Use (ToU) Peak Deferral ===
        # During Peak hours (12:00-17:59, 0.36 SAR/kWh), shift active Deferrable loads (>100W) to Off-Peak.
        deferred_cols: set[str] = set()
        if self.config.tou_defer_peak_deferrables and tariff_period == "peak":
            for spec in self.specs:
                if (
                    spec.priority == Priority.DEFERRABLE
                    and raw_appliances.get(spec.column, 0.0) > 100.0
                    and spec.column not in self.manual_off_columns
                ):
                    deferred_cols.add(spec.column)
                    actions.append(f"ToU Peak Defer: {spec.name} shifted to Off-Peak")

        # === [STEP 2] Compute Current House Load After ToU & Existing States ===
        managed_total, _ = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)

        # === [STEP 3] Persistence Check (2-Min Confirmation) & Priority Load Shedding ===
        # Count consecutive minutes exceeding upper_threshold_w (3000W) to ignore 1-minute transient spikes.
        overload_detected = managed_total > self.config.upper_threshold_w
        if overload_detected:
            self.consecutive_overload_ticks += 1
        else:
            self.consecutive_overload_ticks = 0

        if self.consecutive_overload_ticks >= self.config.persistence_ticks:
            # Overload confirmed for >= 2 consecutive minutes -> shed/ECO flexible appliances by priority
            for spec in self.shed_candidates:
                if managed_total <= self.config.upper_threshold_w:
                    break
                base_w = float(raw_appliances.get(spec.column, 0.0))
                if base_w <= 15.0 or spec.column in self.shed_columns or spec.column in deferred_cols:
                    continue

                # Adjustable loads (Heater, TV, PC) enter ECO mode first before full shedding
                if spec.priority == Priority.ADJUSTABLE and spec.eco_reduction > 0 and spec.column not in self.eco_columns:
                    self.eco_columns.add(spec.column)
                    managed_total, _ = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)
                    actions.append(f"Fog ECO Mode: {spec.name} reduced by {int(spec.eco_reduction * 100)}%")
                else:
                    # Deferrable loads (Dryer, Washer, Dishwasher) are paused immediately
                    self.shed_columns.add(spec.column)
                    managed_total, _ = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)
                    actions.append(f"Fog Load Shed: {spec.name} paused (>{int(self.config.upper_threshold_w)}W)")

        # === [STEP 4] Hysteresis Band Safe Restore (Below 2500 W) ===
        # Only restore previously reduced/shed appliances once load drops safely under lower_threshold_w
        # to prevent rapid ON/OFF appliance chattering.
        elif managed_total < self.config.lower_threshold_w and (self.shed_columns or self.eco_columns):
            # Hysteresis restore: only restore once safely below lower_threshold_w
            for col in list(self.eco_columns):
                self.eco_columns.remove(col)
                actions.append(f"Fog Restore: {self.spec_by_col[col].name} returned to normal")
                managed_total, _ = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)
                if managed_total >= self.config.lower_threshold_w:
                    break

            for col in list(self.shed_columns):
                if managed_total >= self.config.lower_threshold_w:
                    break
                # Peek if restoring keeps load safely below upper threshold
                est_w = float(raw_appliances.get(col, 0.0))
                if managed_total + est_w < self.config.upper_threshold_w:
                    self.shed_columns.remove(col)
                    actions.append(f"Fog Restore: {self.spec_by_col[col].name} resumed")
                    managed_total, _ = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)

        # Finalize readings after decisions
        managed_total, readings = self._compute_managed_power(raw_appliances, raw_aggregate, deferred_cols)
        saved_w = max(0.0, round(raw_aggregate - managed_total, 2))

        # === [STEP 5] Local Data Aggregation & Offline Store-and-Forward Buffer ===
        # Accumulate 10 minutes of aggregate power locally (NO appliance names -> preserves privacy).
        # Every 10 ticks, pack 1 compact summary (220 B) into pending_summaries.
        # If Internet is online, flush all buffered summaries to the Cloud; if offline, hold locally.
        self._window_baseline_sum += raw_aggregate
        self._window_managed_sum += managed_total
        self._window_ticks += 1

        wan_bytes_sent = 0
        cloud_summary_sent = False

        if self._window_ticks >= self.config.aggregation_interval:
            # Create one privacy-preserving 10-minute summary packet (aggregate averages only)
            summary_pkt = {
                "timestamp": timestamp,
                "avg_baseline_w": round(self._window_baseline_sum / self._window_ticks, 2),
                "avg_managed_w": round(self._window_managed_sum / self._window_ticks, 2),
                "ticks": self._window_ticks,
            }
            self.pending_summaries.append(summary_pkt)
            self._window_baseline_sum = 0.0
            self._window_managed_sum = 0.0
            self._window_ticks = 0

        if internet_online and self.pending_summaries:
            # Flush buffered summaries to Cloud (220 bytes per 10-min summary -> 30.94 KB/day)
            wan_bytes_sent = len(self.pending_summaries) * self.config.fog_summary_bytes
            self.pending_summaries.clear()
            cloud_summary_sent = True

        # === [STEP 6] Simulated Local LAN Latency (4-14 ms, Fixed Seed = 42) ===
        # Fog executes inside the Home LAN (1-hop Wi-Fi/Ethernet), independent of WAN outages.
        latency_ms = round(self.rng.uniform(self.config.fog_latency_ms_min, self.config.fog_latency_ms_max), 2)

        return TickDecision(
            timestamp=timestamp,
            hour=hour,
            tariff_period=tariff_period,
            tariff_rate_sar=tariff_rate,
            mode="fog",
            internet_online=internet_online,
            baseline_total_w=round(raw_aggregate, 2),
            managed_total_w=managed_total,
            saved_w=saved_w,
            overload_detected=overload_detected,
            ems_active=True,  # Fog ALWAYS stays active even when internet is down!
            latency_ms=latency_ms,
            wan_bytes_sent=wan_bytes_sent,
            appliances=readings,
            actions=actions,
            cloud_summary_sent=cloud_summary_sent,
        )
