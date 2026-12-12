"""Configuration for REFIT houses, appliance priorities, ToU tariffs, and Fog/Cloud parameters."""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List


# === [1] APPLIANCE PRIORITY LEVELS (Enum) ===
# Defines which appliances are protected vs. sheddable during peak overloads.
class Priority(str, Enum):
    CRITICAL = "critical"        # Never shed (Fridge, Freezers)
    ADJUSTABLE = "adjustable"    # Can be reduced / eco-mode or shed last (Heater, TV, Computer)
    DEFERRABLE = "deferrable"    # First to shed / shift to off-peak (Dryer, Washer, Dishwasher)


# === [2] APPLIANCE SPECIFICATION MODEL (Immutable Dataclass) ===
# Maps each REFIT CSV column (Appliance1..9) to its priority, shedding order, and ECO factor.
@dataclass(frozen=True)
class ApplianceSpec:
    column: str          # CSV column name in REFIT (Appliance1..Appliance9)
    name: str            # Human-readable name
    priority: Priority
    shed_order: int      # Lower number = shed first (0 means never shed)
    eco_reduction: float # Fraction reduced in ECO mode (e.g. 0.30 = 30% reduction)


# === [3] HOUSE CONFIGURATIONS (REFIT House 1 & House 2) ===
# Allows the same FogEMS engine to generalize across multiple homes without changing code.
# Official REFIT House 1 mapping (Murray et al., Nature Scientific Data, 2016)
REFIT_HOUSE_1_APPLIANCES: List[ApplianceSpec] = [
    ApplianceSpec("Appliance1", "Fridge", Priority.CRITICAL, shed_order=0, eco_reduction=0.0),
    ApplianceSpec("Appliance2", "Chest Freezer", Priority.CRITICAL, shed_order=0, eco_reduction=0.0),
    ApplianceSpec("Appliance3", "Upright Freezer", Priority.CRITICAL, shed_order=0, eco_reduction=0.0),
    ApplianceSpec("Appliance4", "Tumble Dryer", Priority.DEFERRABLE, shed_order=1, eco_reduction=0.0),
    ApplianceSpec("Appliance5", "Washing Machine", Priority.DEFERRABLE, shed_order=2, eco_reduction=0.0),
    ApplianceSpec("Appliance6", "Dishwasher", Priority.DEFERRABLE, shed_order=3, eco_reduction=0.0),
    ApplianceSpec("Appliance9", "Electric Heater", Priority.ADJUSTABLE, shed_order=4, eco_reduction=0.30),
    ApplianceSpec("Appliance8", "Television Site", Priority.ADJUSTABLE, shed_order=5, eco_reduction=0.20),
    ApplianceSpec("Appliance7", "Computer Site", Priority.ADJUSTABLE, shed_order=6, eco_reduction=0.15),
]

# Official REFIT House 2 mapping (for multi-house generalizability testing)
REFIT_HOUSE_2_APPLIANCES: List[ApplianceSpec] = [
    ApplianceSpec("Appliance1", "Fridge-Freezer", Priority.CRITICAL, shed_order=0, eco_reduction=0.0),
    ApplianceSpec("Appliance2", "Washing Machine", Priority.DEFERRABLE, shed_order=1, eco_reduction=0.0),
    ApplianceSpec("Appliance3", "Dishwasher", Priority.DEFERRABLE, shed_order=2, eco_reduction=0.0),
    ApplianceSpec("Appliance4", "Television", Priority.ADJUSTABLE, shed_order=5, eco_reduction=0.20),
    ApplianceSpec("Appliance5", "Microwave", Priority.ADJUSTABLE, shed_order=6, eco_reduction=0.0),
    ApplianceSpec("Appliance6", "Toaster", Priority.ADJUSTABLE, shed_order=7, eco_reduction=0.0),
    ApplianceSpec("Appliance7", "Hi-Fi", Priority.ADJUSTABLE, shed_order=4, eco_reduction=0.25),
    ApplianceSpec("Appliance8", "Kettle", Priority.DEFERRABLE, shed_order=3, eco_reduction=0.0),
    ApplianceSpec("Appliance9", "Overhead Fan", Priority.ADJUSTABLE, shed_order=8, eco_reduction=0.30),
]

HOUSE_SPECS: Dict[str, List[ApplianceSpec]] = {
    "house_1": REFIT_HOUSE_1_APPLIANCES,
    "house_2": REFIT_HOUSE_2_APPLIANCES,
}


# === [4] SYSTEM & NETWORK SIMULATION PARAMETERS (EMSConfig) ===
# Centralizes all thresholds (3000W/2500W), persistence (2 ticks), aggregation (10 min),
# statistical LAN/WAN latency ranges, and packet sizes (640 B raw vs. 220 B summary).
@dataclass
class EMSConfig:
    """Tunable parameters for the Fog/Cloud Energy Management System."""
    upper_threshold_w: float = 3000.0   # Trigger load shedding above this power (Watts)
    lower_threshold_w: float = 2500.0   # Restore shed appliances below this power (Hysteresis band)
    persistence_ticks: int = 2          # Consecutive readings above threshold before shedding
    aggregation_interval: int = 10      # Fog sends 1 summary packet to Cloud every N ticks (10 min)
    tou_defer_peak_deferrables: bool = True  # Shift deferrable loads during peak tariff hours

    # Simulated realistic network parameters (for Fog vs. Cloud-Only comparison)
    fog_latency_ms_min: float = 4.0
    fog_latency_ms_max: float = 14.0
    cloud_latency_ms_min: float = 160.0
    cloud_latency_ms_max: float = 340.0

    # Payload sizes in bytes (JSON telemetry packet vs. aggregated summary)
    raw_packet_bytes: int = 640         # Full per-appliance raw telemetry + headers
    fog_summary_bytes: int = 220        # Anonymized aggregated summary packet


# === [5] TIME-OF-USE (ToU) ELECTRICITY TARIFF FUNCTION ===
# Returns the pricing tier and SAR/kWh rate for a given hour of the day (0..23).
def get_tou_tariff(hour: int) -> tuple[str, float]:
    """
    Time-of-Use (ToU) electricity tariff (SAR/kWh) based on residential peak periods:
      - Off-Peak (23:00 - 06:59): 0.18 SAR/kWh
      - Mid-Peak (07:00 - 11:59, 18:00 - 22:59): 0.24 SAR/kWh
      - Peak     (12:00 - 17:59): 0.36 SAR/kWh
    """
    if 12 <= hour < 18:
        return ("peak", 0.36)
    if 7 <= hour < 12 or 18 <= hour < 23:
        return ("mid_peak", 0.24)
    return ("off_peak", 0.18)
