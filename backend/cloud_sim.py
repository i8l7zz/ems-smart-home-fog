"""
Cloud-Only EMS Simulator for A/B Performance Comparison against Fog Mode.

Runs the exact same EMS control rules, EXCEPT:
  1. Every raw per-appliance reading is streamed over WAN to the remote Cloud (high bandwidth + lower privacy).
  2. Every control decision incurs realistic WAN round-trip latency + jitter (160-340 ms).
  3. When Internet connectivity drops (offline outage), Cloud-Only EMS CANNOT respond or shed overloads.
"""

from typing import Dict, List, Optional
import random

from backend.config import ApplianceSpec, EMSConfig, get_tou_tariff
from backend.fog_ems import ApplianceReading, FogEMSEngine, TickDecision


# === [1] CLOUD-ONLY COMPARATOR CLASS (OOP Composition Pattern) ===
# Uses composition (embeds FogEMSEngine as self._rule_engine) so BOTH Fog and Cloud execute
# the exact same EMS rules, isolating ONLY architectural network differences (WAN RTT, bandwidth, outages).
class CloudOnlyEMSSimulator:
    """Simulates a centralized Cloud-Only HEMS for direct benchmarking against Fog."""

    def __init__(self, specs: List[ApplianceSpec], config: Optional[EMSConfig] = None, seed: int = 99):
        self.specs = specs
        self.config = config or EMSConfig()
        # Independent fixed-seed PRNG (seed=99) for reproducible WAN RTT & jitter modeling
        self.rng = random.Random(seed)
        # Composition: reuse the exact same rule engine so algorithm comparison is 100% fair
        self._rule_engine = FogEMSEngine(specs=specs, config=self.config, seed=seed)

    def reset(self) -> None:
        self._rule_engine.reset()

    def set_manual_override(self, column: str, turn_off: bool) -> None:
        self._rule_engine.set_manual_override(column, turn_off)

    def process_tick(
        self,
        timestamp: str,
        hour: int,
        raw_aggregate: float,
        raw_appliances: Dict[str, float],
        internet_online: bool = True,
    ) -> TickDecision:
        tariff_period, tariff_rate = get_tou_tariff(hour)

        # === [2] INTERNET OFFLINE CASE (0% Availability in Cloud-Only) ===
        if not internet_online:
            # Cloud unreachable: no control actions possible, house runs completely unmanaged!
            readings = [
                ApplianceReading(
                    column=spec.column,
                    name=spec.name,
                    priority=spec.priority.value,
                    baseline_w=round(max(0.0, float(raw_appliances.get(spec.column, 0.0))), 2),
                    managed_w=round(max(0.0, float(raw_appliances.get(spec.column, 0.0))), 2),
                    status="ON" if float(raw_appliances.get(spec.column, 0.0)) > 10.0 else "IDLE",
                )
                for spec in self.specs
            ]
            overload = raw_aggregate > self.config.upper_threshold_w
            actions = ["CLOUD UNREACHABLE: Internet offline — EMS control suspended!"]
            if overload:
                actions.append(f"UNMITIGATED OVERLOAD: {round(raw_aggregate, 1)}W exceeds {int(self.config.upper_threshold_w)}W")

            return TickDecision(
                timestamp=timestamp,
                hour=hour,
                tariff_period=tariff_period,
                tariff_rate_sar=tariff_rate,
                mode="cloud",
                internet_online=False,
                baseline_total_w=round(raw_aggregate, 2),
                managed_total_w=round(raw_aggregate, 2),
                saved_w=0.0,
                overload_detected=overload,
                ems_active=False,
                latency_ms=0.0,  # Timed out / unreachable
                wan_bytes_sent=0,
                appliances=readings,
                actions=actions,
                cloud_summary_sent=False,
            )

        # === [3] INTERNET ONLINE CASE (Identical Rules + WAN RTT + Raw 640B Streaming) ===
        # Execute same EMS rules in remote cloud with WAN RTT latency & raw payload
        decision = self._rule_engine.process_tick(
            timestamp=timestamp,
            hour=hour,
            raw_aggregate=raw_aggregate,
            raw_appliances=raw_appliances,
            internet_online=True,
        )

        # Statistical WAN round-trip delay (160-340 ms) + 8% probability of congestion spike (+80-180 ms)
        wan_latency = self.rng.uniform(self.config.cloud_latency_ms_min, self.config.cloud_latency_ms_max)
        if self.rng.random() < 0.08:
            wan_latency += self.rng.uniform(80.0, 180.0)  # Congestion spike

        decision.mode = "cloud"
        decision.latency_ms = round(wan_latency, 2)
        # Cloud-Only uploads a 640-byte raw per-appliance packet every single online minute (825 KB/day)
        decision.wan_bytes_sent = self.config.raw_packet_bytes
        decision.cloud_summary_sent = True
        decision.actions = [a.replace("Fog ", "Cloud ") for a in decision.actions]
        return decision
