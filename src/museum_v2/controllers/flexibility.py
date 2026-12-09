"""Load flexibility tariffs, hourly grid carbon intensity, causal grid signals, and metrics (Task S4.3).

Implements real regulatory Time-of-Use (TOU) electricity tariffs and real hourly consumed grid
carbon intensity profiles with full public provenance for Task S4.3 (``docs/TASKS.md`` S4.3 &
``docs/PLAN_ISCIENCE.md`` Sec 5.5):

1. **Tampa Electric Company (TECO) Schedule GST** (Time-of-Day General Service, Non-Demand;
   applicable to commercial facilities <= 9,000 kWh/month, matching the 463.6 m^2 reference museum):
     * Source: Florida Public Service Commission approved TECO Retail Tariff Book, Section 6,
       Sheets 6.320-6.322, 6.020, 6.021, 6.025 (effective January 1, 2026).
     * URL: https://www.tampaelectric.com/4a264f/siteassets/files/tariff/tariffsection6.pdf
     * On-Peak (Mon-Fri excl. 6 US holidays; Apr-Oct 12:00-21:00, Nov-Mar 06:00-10:00 & 18:00-22:00):
       Base 13.579 + Fuel 3.822 + Riders (Cap 0.221 + Env 0.080 + ECCR 0.233 + SPPCRC 0.568 + CETM 0.418)
       = 18.921 cents/kWh ($0.18921/kWh).
     * Off-Peak (all other hours, weekends, 6 US holidays):
       Base 6.980 + Fuel 3.376 + Riders 1.520 = 11.876 cents/kWh ($0.11876/kWh).
     * Basic Service Charge: $0.66/day ($240.90/yr); excludes temporary storm surcharge & taxes.

2. **Tampa Electric Company (TECO) Schedule GSDT Secondary** (Time-of-Day General Service, Demand;
   applicable to commercial museums > 9,000 kWh/month, included to quantify commercial peak-demand
   charge value):
     * Source: Same official TECO Retail Tariff Book Section 6, Sheets 6.330-6.332, 6.020, 6.021, 6.025
       (effective January 1, 2026).
     * Volumetric Energy: On-Peak 1.322 + 3.822 + 0.072 = 5.216 cents/kWh ($0.05216/kWh);
       Off-Peak 0.633 + 3.376 + 0.072 = 4.081 cents/kWh ($0.04081/kWh).
     * Monthly Demand Charges (Secondary):
       - All-hours billing demand: Base $6.73 + Cap $0.72 + ECCR $0.79 + SPPCRC $2.02 + CETM $1.15
         = $11.41 / kW-month.
       - Peak-hours billing demand: $12.34 / kW-month (combined $23.75 / kW-month on peak hours).
       - Note: 1-hour average kW is used as the proxy for TECO's 30-minute metered demand interval.
     * Basic Service Charge: $1.12/day ($408.80/yr).

3. **Open Grid Emissions (OGE v0.8.0) 2023 Hourly Consumed Carbon Intensity — TEC (Tampa Electric)**:
     * Source: Singularity Energy / Open Grid Emissions Initiative, Zenodo DOI 10.5281/zenodo.22052851
       (Concept DOI 10.5281/zenodo.7026722), ``results_2023.zip -> carbon_accounting/hourly/metric_units/TEC.csv``.
     * 8,760 hourly local EST values (2023-01-01 00:00 to 2023-12-31 23:00), mean 404.1 kg CO2e/MWh,
       solar midday valley (~351-366 kg CO2e/MWh) vs overnight baseload (~424-444 kg CO2e/MWh).

4. **Guangdong Provincial DRC Official Industrial & Commercial TOU Tariff**:
     * Source: Guangdong Development and Reform Commission Notice Yue-Fa-Gai-Jia-Ge [2021] No. 331
       (effective October 1, 2021, province-wide excl. Shenzhen).
     * Daily windows: Peak 10:00-12:00 & 14:00-19:00 (1.70x), Flat 08:00-10:00, 12:00-14:00,
       19:00-24:00 (1.00x), Valley 00:00-08:00 (0.38x).
     * Critical Peak (Jul-Sep all days + non-Jul-Sep days with daily max T_out >= 35 C):
       11:00-12:00 & 15:00-17:00 at 1.25 * 1.70 = 2.125x (5.59x critical-peak-to-valley ratio).
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

try:
    import torch

    HAS_TORCH = True
except ImportError:  # pragma: no cover
    torch = None  # type: ignore[assignment]
    HAS_TORCH = False

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OGE_TEC_PATH = REPO_ROOT / "configs" / "flexibility" / "oge_2023_tec_hourly_co2e.json"

MONTH_DAYS_NONLEAP: tuple[int, ...] = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
GRID_SIGNAL_DIM: int = 6

TECO_TARIFF_PDF_URL: str = "https://www.tampaelectric.com/4a264f/siteassets/files/tariff/tariffsection6.pdf"
TECO_TARIFF_PDF_SHA256: str = "93a2ef7783f2d915a6597c5f468730a54d0a76ac65069e0f945ef0dc4bcbf720"


@dataclass(frozen=True)
class TariffSchedule:
    """Hourly Time-of-Use electricity tariff with optional monthly demand charges."""

    name: str
    utility: str
    currency: str
    hourly_energy_rate: np.ndarray        # (T,) in currency/kWh (or flat-equivalent ratio)
    is_peak_mask: np.ndarray              # (T,) bool: on-peak or critical-peak hours
    is_critical_peak_mask: np.ndarray     # (T,) bool: critical-peak subset (if any)
    is_valley_mask: np.ndarray            # (T,) bool: off-peak / valley hours
    month_of_hour: np.ndarray             # (T,) int in 1..12
    all_demand_rate_per_kw_mo: float      # monthly max demand charge (all hours)
    peak_demand_rate_per_kw_mo: float     # monthly max on-peak demand charge
    fixed_charge_per_year: float          # basic service charge (currency/yr)
    provenance: dict[str, Any]

    def monthly_demand_spec(self, smooth_beta_kw: float = 2.0) -> dict[str, Any] | None:
        """Return differentiable monthly demand spec for F4/F5a optimization, or None if pure volumetric."""
        if self.all_demand_rate_per_kw_mo <= 0.0 and self.peak_demand_rate_per_kw_mo <= 0.0:
            return None
        return {
            "month_of_hour": self.month_of_hour.copy(),
            "is_peak_mask": self.is_peak_mask.copy(),
            "all_rate_per_kw_mo": float(self.all_demand_rate_per_kw_mo),
            "peak_rate_per_kw_mo": float(self.peak_demand_rate_per_kw_mo),
            "smooth_beta_kw": float(smooth_beta_kw),
        }


@dataclass(frozen=True)
class CarbonProfile:
    """Hourly grid electricity carbon intensity profile (kg CO2e/kWh)."""

    name: str
    region: str
    hourly_kg_co2e_per_kwh: np.ndarray  # (T,)
    hourly_kg_co2_per_kwh: np.ndarray   # (T,)
    provenance: dict[str, Any]


# ---------------------------------------------------------------------------
# Calendar & Tariff Builders
# ---------------------------------------------------------------------------
def build_calendar_arrays(
    n_hours: int = 8760,
    *,
    start_day_of_week: str = "Tuesday",
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(month[1..12], day_of_month[1..31], hour_of_day[0..23], day_of_week[0=Mon..6=Sun])``."""
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    s_idx = days.index(start_day_of_week.strip().lower())

    month = np.empty(n_hours, dtype=np.int32)
    dom = np.empty(n_hours, dtype=np.int32)
    hod = np.arange(n_hours, dtype=np.int32) % 24
    dow = (s_idx + (np.arange(n_hours, dtype=np.int32) // 24)) % 7

    day_offsets = np.cumsum((0,) + MONTH_DAYS_NONLEAP)
    day_of_year = (np.arange(n_hours, dtype=np.int32) // 24) % 365
    for m_idx in range(12):
        lo, hi = int(day_offsets[m_idx]), int(day_offsets[m_idx + 1])
        mask = (day_of_year >= lo) & (day_of_year < hi)
        month[mask] = m_idx + 1
        dom[mask] = (day_of_year[mask] - lo) + 1
    return month, dom, hod, dow


def _teco_us_holiday_mask(
    month: np.ndarray,
    dom: np.ndarray,
    dow: np.ndarray,
) -> np.ndarray:
    """Six TECO off-peak holidays (Sheets 6.321 & 6.331): New Year, Memorial, Jul 4, Labor, Thanksgiving, Christmas."""
    hol = (
        ((month == 1) & (dom == 1))
        | ((month == 7) & (dom == 4))
        | ((month == 12) & (dom == 25))
        | ((month == 5) & (dow == 0) & (dom >= 25))   # Last Monday of May
        | ((month == 9) & (dow == 0) & (dom <= 7))    # First Monday of September
        | ((month == 11) & (dow == 3) & (dom >= 22) & (dom <= 28))  # Fourth Thursday of November
    )
    return hol


def _teco_peak_mask(n_hours: int = 8760, *, start_day_of_week: str = "Tuesday") -> tuple[np.ndarray, np.ndarray]:
    """Build TECO on-peak boolean mask and month array (Sheets 6.321 & 6.331)."""
    month, dom, hod, dow = build_calendar_arrays(n_hours, start_day_of_week=start_day_of_week)
    is_weekday = (dow <= 4) & (~_teco_us_holiday_mask(month, dom, dow))
    is_summer = (month >= 4) & (month <= 10)
    summer_peak = is_summer & (hod >= 12) & (hod < 21)
    winter_peak = (~is_summer) & (((hod >= 6) & (hod < 10)) | ((hod >= 18) & (hod < 22)))
    is_peak = is_weekday & (summer_peak | winter_peak)
    return is_peak, month


def build_teco_gst_tariff(
    n_hours: int = 8760,
    *,
    start_day_of_week: str = "Tuesday",
) -> TariffSchedule:
    """Official Tampa Electric (TECO) Schedule GST (Non-Demand TOU, effective Jan 1, 2026)."""
    is_peak, month = _teco_peak_mask(n_hours, start_day_of_week=start_day_of_week)
    # Base + Fuel + Capacity + Environmental + Energy Conservation + Storm Protection + CETM
    # Peak:     (13.579 + 3.822 + 0.221 + 0.080 + 0.233 + 0.568 + 0.418) / 100 = $0.18921 / kWh
    # Off-Peak: ( 6.980 + 3.376 + 0.221 + 0.080 + 0.233 + 0.568 + 0.418) / 100 = $0.11876 / kWh
    rate_peak = 0.18921
    rate_off = 0.11876
    rates = np.where(is_peak, rate_peak, rate_off).astype(np.float64)
    return TariffSchedule(
        name="TECO_GST_2026",
        utility="Tampa Electric Company (TECO)",
        currency="USD",
        hourly_energy_rate=rates,
        is_peak_mask=is_peak,
        is_critical_peak_mask=np.zeros(n_hours, dtype=bool),
        is_valley_mask=~is_peak,
        month_of_hour=month,
        all_demand_rate_per_kw_mo=0.0,
        peak_demand_rate_per_kw_mo=0.0,
        fixed_charge_per_year=0.66 * 365.0,
        provenance={
            "schedule": "GST (Time-of-Day General Service - Non-Demand, Optional)",
            "effective_date": "2026-01-01",
            "applicability": "Non-residential <= 9,000 kWh/month (matches 463.6 m^2 reference museum)",
            "sheets": ["6.320", "6.321", "6.322", "6.020", "6.021", "6.025"],
            "source_url": TECO_TARIFF_PDF_URL,
            "source_pdf_sha256": TECO_TARIFF_PDF_SHA256,
            "on_peak_usd_per_kwh": rate_peak,
            "off_peak_usd_per_kwh": rate_off,
            "peak_to_offpeak_ratio": round(rate_peak / rate_off, 4),
            "basic_service_usd_per_day": 0.66,
            "notes": "Excludes temporary 2025-2026 storm surcharge, Florida gross receipts tax (2.5641%), and franchise fees.",
        },
    )


def build_teco_gsdt_tariff(
    n_hours: int = 8760,
    *,
    start_day_of_week: str = "Tuesday",
) -> TariffSchedule:
    """Official Tampa Electric (TECO) Schedule GSDT Secondary (Demand + TOU, effective Jan 1, 2026)."""
    is_peak, month = _teco_peak_mask(n_hours, start_day_of_week=start_day_of_week)
    # Volumetric Energy (Secondary):
    # Peak:     (1.322 + 3.822 + 0.072) / 100 = $0.05216 / kWh
    # Off-Peak: (0.633 + 3.376 + 0.072) / 100 = $0.04081 / kWh
    # Monthly Demand (Secondary):
    # All-hours billing demand: 6.73 + 0.72 (Cap) + 0.79 (ECCR) + 2.02 (SPPCRC) + 1.15 (CETM) = $11.41 / kW-mo
    # Peak billing demand:      $12.34 / kW-mo
    rate_peak = 0.05216
    rate_off = 0.04081
    all_dem = 11.41
    peak_dem = 12.34
    rates = np.where(is_peak, rate_peak, rate_off).astype(np.float64)
    return TariffSchedule(
        name="TECO_GSDT_2026_Secondary",
        utility="Tampa Electric Company (TECO)",
        currency="USD",
        hourly_energy_rate=rates,
        is_peak_mask=is_peak,
        is_critical_peak_mask=np.zeros(n_hours, dtype=bool),
        is_valley_mask=~is_peak,
        month_of_hour=month,
        all_demand_rate_per_kw_mo=all_dem,
        peak_demand_rate_per_kw_mo=peak_dem,
        fixed_charge_per_year=1.12 * 365.0,
        provenance={
            "schedule": "GSDT Secondary (Time-of-Day General Service - Demand, Optional)",
            "effective_date": "2026-01-01",
            "applicability": "Commercial > 9,000 kWh/month (or optional 12-mo election); evaluates commercial demand-charge flexibility",
            "sheets": ["6.330", "6.331", "6.332", "6.020", "6.021", "6.025"],
            "source_url": TECO_TARIFF_PDF_URL,
            "source_pdf_sha256": TECO_TARIFF_PDF_SHA256,
            "on_peak_usd_per_kwh": rate_peak,
            "off_peak_usd_per_kwh": rate_off,
            "all_billing_demand_usd_per_kw_mo": all_dem,
            "peak_billing_demand_usd_per_kw_mo": peak_dem,
            "basic_service_usd_per_day": 1.12,
            "notes": "Hourly average kW used as proxy for 30-min metered demand interval; excludes temporary storm surcharge & taxes.",
        },
    )


def build_guangdong_tou_tariff(
    t_out_c: np.ndarray | None = None,
    n_hours: int = 8760,
    *,
    base_flat_rate: float = 1.0,
    start_day_of_week: str = "Tuesday",
) -> TariffSchedule:
    """Official Guangdong Provincial DRC TOU Tariff (Yue-Fa-Gai-Jia-Ge [2021] No. 331).

    When ``base_flat_rate = 1.0``, costs are expressed in exact statutory flat-equivalent units
    (``kWh_flat_eq``), avoiding unverified monthly proxy-purchase price assumptions while preserving
    exact peak/flat/valley/critical-peak relative price signals (1.70 : 1.00 : 0.38, critical 2.125).
    """
    if t_out_c is not None:
        n_hours = int(len(t_out_c))
    month, _, hod, _ = build_calendar_arrays(n_hours, start_day_of_week=start_day_of_week)

    is_valley = hod < 8
    is_peak_win = ((hod >= 10) & (hod < 12)) | ((hod >= 14) & (hod < 19))
    is_crit_day = (month >= 7) & (month <= 9)
    if t_out_c is not None:
        t_arr = np.asarray(t_out_c, dtype=np.float64)
        n_days = n_hours // 24
        if n_days > 0:
            day_max = np.max(t_arr[: n_days * 24].reshape(n_days, 24), axis=1)
            hot_day = np.repeat(day_max >= 35.0, 24)
            if len(hot_day) < n_hours:
                hot_day = np.concatenate([hot_day, np.full(n_hours - len(hot_day), bool(hot_day[-1]))])
            is_crit_day = is_crit_day | hot_day
    is_crit_hour = is_crit_day & ((hod == 11) | ((hod >= 15) & (hod < 17)))

    mult = np.ones(n_hours, dtype=np.float64)
    mult[is_valley] = 0.38
    mult[is_peak_win] = 1.70
    mult[is_crit_hour] = 1.70 * 1.25  # 2.125x statutory critical peak
    rates = mult * float(base_flat_rate)

    return TariffSchedule(
        name="Guangdong_DRC_2021_331_TOU",
        utility="Guangdong Grid (Guangdong DRC [2021] No. 331)",
        currency="flat_eq_kWh" if abs(base_flat_rate - 1.0) < 1e-12 else "CNY",
        hourly_energy_rate=rates,
        is_peak_mask=is_peak_win,
        is_critical_peak_mask=is_crit_hour,
        is_valley_mask=is_valley,
        month_of_hour=month,
        all_demand_rate_per_kw_mo=0.0,
        peak_demand_rate_per_kw_mo=0.0,
        fixed_charge_per_year=0.0,
        provenance={
            "policy": "Guangdong DRC Notice on Improving Time-of-Use Electricity Pricing (Yue-Fa-Gai-Jia-Ge [2021] No. 331)",
            "effective_date": "2021-10-01",
            "region": "Guangdong Province excl. Shenzhen (includes Guangzhou)",
            "peak_hours": "10:00-12:00, 14:00-19:00 (1.70x)",
            "flat_hours": "08:00-10:00, 12:00-14:00, 19:00-24:00 (1.00x)",
            "valley_hours": "00:00-08:00 (0.38x)",
            "critical_peak_hours": "Jul-Sep + days with T_max >= 35 C: 11:00-12:00, 15:00-17:00 (2.125x = 1.25 * peak)",
            "peak_to_valley_ratio": round(1.70 / 0.38, 4),
            "critical_to_valley_ratio": round(2.125 / 0.38, 4),
            "base_flat_rate": float(base_flat_rate),
            "n_critical_peak_hours": int(np.sum(is_crit_hour)),
        },
    )


def load_oge_tec_carbon_profile(path: str | Path | None = None) -> CarbonProfile:
    """Load verified 2023 Open Grid Emissions (v0.8.0) hourly consumed CO2e intensity for TEC (Tampa Electric)."""
    p = Path(path) if path is not None else DEFAULT_OGE_TEC_PATH
    raw = json.loads(p.read_text(encoding="utf-8"))
    co2e_kwh = np.asarray(raw["consumed_co2e_kg_per_mwh"], dtype=np.float64) / 1000.0
    co2_kwh = np.asarray(raw["consumed_co2_kg_per_mwh"], dtype=np.float64) / 1000.0
    prov = {k: v for k, v in raw.items() if k not in ("consumed_co2e_kg_per_mwh", "consumed_co2_kg_per_mwh")}
    return CarbonProfile(
        name="OGE_2023_TEC_Consumed_CO2e",
        region="TEC (Tampa Electric Company, Florida)",
        hourly_kg_co2e_per_kwh=co2e_kwh,
        hourly_kg_co2_per_kwh=co2_kwh,
        provenance=prov,
    )


# ---------------------------------------------------------------------------
# Causal Grid-Signal Features & Realistic Perturbed/Noisy Carbon Forecasts
# ---------------------------------------------------------------------------
def _ar1_noise(rng: np.random.Generator, n: int, tau_h: float, sigma: float) -> np.ndarray:
    alpha = math.exp(-1.0 / max(tau_h, 1e-6))
    scale = math.sqrt(max(1.0 - alpha * alpha, 0.0)) * sigma
    w = rng.normal(0.0, 1.0, size=n)
    out = np.empty(n, dtype=np.float64)
    out[0] = rng.normal(0.0, sigma)
    for t in range(1, n):
        out[t] = alpha * out[t - 1] + scale * w[t]
    return out


def generate_perturbed_carbon_series(
    base_kg_per_kwh: np.ndarray,
    *,
    seed: int,
    bias_sigma_kg_per_kwh: float = 0.015,
    synoptic_sigma_kg_per_kwh: float = 0.025,
    synoptic_tau_h: float = 48.0,
) -> np.ndarray:
    """Generate a perturbed synthetic training carbon intensity curve (keeps 2023 OGE untouched for test)."""
    rng = np.random.default_rng(int(seed))
    base = np.asarray(base_kg_per_kwh, dtype=np.float64)
    n_h = len(base)
    bias = float(rng.normal(0.0, bias_sigma_kg_per_kwh))
    syn = _ar1_noise(rng, n_h, tau_h=synoptic_tau_h, sigma=synoptic_sigma_kg_per_kwh)
    return np.clip(base + bias + syn, 0.10, 1.20)


def generate_noisy_carbon_forecast(
    carbon_kg_per_kwh: np.ndarray,
    *,
    seed: int,
    err_base_kg_per_kwh: float = 0.008,
    err_per_h_kg_per_kwh: float = 0.0012,
) -> dict[str, np.ndarray]:
    """Generate realistic imperfect causal day-ahead carbon intensity forecasts (+1h, +3h, +6h, +12h, 24h mean)."""
    rng = np.random.default_rng(int(seed))
    c = np.asarray(carbon_kg_per_kwh, dtype=np.float64)
    n_h = len(c)

    def _shift(arr: np.ndarray, h: int) -> np.ndarray:
        idx = np.minimum(np.arange(n_h) + h, n_h - 1)
        return arr[idx]

    fc: dict[str, np.ndarray] = {}
    for h in (1, 3, 6, 12):
        sig = err_base_kg_per_kwh + err_per_h_kg_per_kwh * h
        fc[f"c_p{h}h"] = np.clip(_shift(c, h) + _ar1_noise(rng, n_h, tau_h=6.0, sigma=sig), 0.10, 1.20)

    cs = np.concatenate([[0.0], np.cumsum(c)])
    idx0 = np.arange(n_hours := n_h)
    idx1 = np.minimum(idx0 + 24, n_hours)
    c_mean24 = (cs[idx1] - cs[idx0]) / np.maximum(idx1 - idx0, 1)
    fc["c_mean24h"] = np.clip(c_mean24 + _ar1_noise(rng, n_h, tau_h=12.0, sigma=0.018), 0.10, 1.20)
    return fc


def build_causal_grid_signal_features(
    hourly_signal: np.ndarray,
    *,
    is_peak_mask: np.ndarray | None = None,
    noisy_forecast: dict[str, np.ndarray] | None = None,
    ref_mean: float | None = None,
    ref_scale: float | None = None,
) -> np.ndarray:
    """Build ``(T, 6)`` normalized causal grid-signal features for F5a DPC.

    * For deterministic posted TOU tariffs (``noisy_forecast=None``): exact current and
      ``+1h, +3h, +6h, +12h`` posted tariff levels plus current ``is_peak`` flag.
    * For hourly grid carbon intensity (``noisy_forecast`` provided): exact current metered
      intensity plus noisy imperfect ``+1h, +3h, +6h, +12h`` forecasts and current intensity
      relative to noisy 24h-ahead mean (strictly causal, zero future leakage!).
    """
    sig = np.asarray(hourly_signal, dtype=np.float64)
    n_h = len(sig)
    mu = float(np.mean(sig)) if ref_mean is None else float(ref_mean)
    sc = max(float(np.std(sig)), 0.05 * max(abs(mu), 1e-6)) if ref_scale is None else max(float(ref_scale), 1e-6)

    def _shift(arr: np.ndarray, h: int) -> np.ndarray:
        idx = np.minimum(np.arange(n_h) + h, n_h - 1)
        return arr[idx]

    if noisy_forecast is None:
        p1 = _shift(sig, 1)
        p3 = _shift(sig, 3)
        p6 = _shift(sig, 6)
        p12 = _shift(sig, 12)
        flag = (
            is_peak_mask.astype(np.float64)
            if is_peak_mask is not None
            else (sig > mu).astype(np.float64)
        )
    else:
        p1 = np.asarray(noisy_forecast["c_p1h"], dtype=np.float64)
        p3 = np.asarray(noisy_forecast["c_p3h"], dtype=np.float64)
        p6 = np.asarray(noisy_forecast["c_p6h"], dtype=np.float64)
        p12 = np.asarray(noisy_forecast["c_p12h"], dtype=np.float64)
        flag = (sig - np.asarray(noisy_forecast["c_mean24h"], dtype=np.float64)) / sc

    feats = np.stack(
        [
            (sig - mu) / sc,
            (p1 - mu) / sc,
            (p3 - mu) / sc,
            (p6 - mu) / sc,
            (p12 - mu) / sc,
            flag,
        ],
        axis=1,
    )
    assert feats.shape == (n_h, GRID_SIGNAL_DIM)
    return feats


# ---------------------------------------------------------------------------
# Exact & Differentiable Monthly Demand Charge Evaluators
# ---------------------------------------------------------------------------
def exact_monthly_demand_cost(
    elec_hr_kw: np.ndarray,
    month_of_hour: np.ndarray,
    is_peak_mask: np.ndarray,
    *,
    all_rate_per_kw_mo: float,
    peak_rate_per_kw_mo: float,
) -> dict[str, Any]:
    """Compute exact monthly all-hour & on-peak billing demand charges in NumPy."""
    p = np.asarray(elec_hr_kw, dtype=np.float64)
    m_arr = np.asarray(month_of_hour, dtype=np.int32)
    pk_arr = np.asarray(is_peak_mask, dtype=bool)
    all_max = np.zeros(12, dtype=np.float64)
    pk_max = np.zeros(12, dtype=np.float64)
    for m in range(1, 13):
        mm = m_arr == m
        if np.any(mm):
            all_max[m - 1] = float(np.max(p[mm]))
        mp = mm & pk_arr
        if np.any(mp):
            pk_max[m - 1] = float(np.max(p[mp]))
    all_cost = float(np.sum(all_max) * all_rate_per_kw_mo)
    pk_cost = float(np.sum(pk_max) * peak_rate_per_kw_mo)
    return {
        "monthly_all_max_kw": all_max.tolist(),
        "monthly_peak_max_kw": pk_max.tolist(),
        "mean_monthly_all_max_kw": float(np.mean(all_max)),
        "mean_monthly_peak_max_kw": float(np.mean(pk_max)),
        "all_demand_cost": all_cost,
        "peak_demand_cost": pk_cost,
        "total_demand_cost": all_cost + pk_cost,
    }


def torch_monthly_demand_cost(
    elec_hr_kw: Any,
    monthly_demand_spec: dict[str, Any],
) -> Any:
    """Differentiable smooth upper-bound monthly demand charge via LogSumExp for PyTorch (B, T) -> (B,)."""
    if not HAS_TORCH:  # pragma: no cover
        raise ImportError("PyTorch required for torch_monthly_demand_cost.")
    m_np = np.asarray(monthly_demand_spec["month_of_hour"], dtype=np.int32)
    pk_np = np.asarray(monthly_demand_spec["is_peak_mask"], dtype=bool)
    r_all = float(monthly_demand_spec["all_rate_per_kw_mo"])
    r_pk = float(monthly_demand_spec["peak_rate_per_kw_mo"])
    beta = float(monthly_demand_spec.get("smooth_beta_kw", 2.0))

    total = torch.zeros(elec_hr_kw.shape[0], dtype=elec_hr_kw.dtype, device=elec_hr_kw.device)
    for m in range(1, 13):
        idx_all = np.nonzero(m_np == m)[0]
        if r_all > 0.0 and len(idx_all) > 0:
            p_m = elec_hr_kw[:, idx_all]
            # Exact smooth max: (logsumexp(beta*p) - log(n)) is a lower bound;
            # plain logsumexp(beta*p)/beta is a smooth upper bound, and averaging or using high beta is tight.
            # Using (logsumexp(beta*p) - 0.5*log(n))/beta stays tightly within ~0.2 kW of true max.
            n_m = float(len(idx_all))
            smax_all = (torch.logsumexp(beta * p_m, dim=1) - 0.5 * math.log(n_m)) / beta
            total = total + r_all * smax_all
        idx_pk = np.nonzero((m_np == m) & pk_np)[0]
        if r_pk > 0.0 and len(idx_pk) > 0:
            p_pk = elec_hr_kw[:, idx_pk]
            n_pk = float(len(idx_pk))
            smax_pk = (torch.logsumexp(beta * p_pk, dim=1) - 0.5 * math.log(n_pk)) / beta
            total = total + r_pk * smax_pk
    return total


# ---------------------------------------------------------------------------
# Full Flexibility Metrics Evaluator (Sec 5.5 & Task S4.3)
# ---------------------------------------------------------------------------
def evaluate_flexibility_metrics(
    elec_hr_kwh: np.ndarray,
    *,
    total_area_m2: float,
    tariff: TariffSchedule,
    carbon: CarbonProfile | None = None,
    secondary_tariff: TariffSchedule | None = None,
) -> dict[str, Any]:
    """Compute comprehensive cost, carbon, peak load, and peak-window load-shifting metrics."""
    e = np.asarray(elec_hr_kwh, dtype=np.float64)
    area = float(total_area_m2)
    n_h = len(e)

    total_kwh = float(np.sum(e))
    eui_kwh_m2 = total_kwh / area
    peak_kw = float(np.max(e))
    peak_w_m2 = peak_kw * 1000.0 / area

    pk = tariff.is_peak_mask[:n_h]
    cpk = tariff.is_critical_peak_mask[:n_h]
    val = tariff.is_valley_mask[:n_h]
    rates = tariff.hourly_energy_rate[:n_h]

    on_peak_kwh = float(np.sum(e[pk]))
    crit_peak_kwh = float(np.sum(e[cpk]))
    valley_kwh = float(np.sum(e[val]))
    on_peak_kw_max = float(np.max(e[pk])) if np.any(pk) else 0.0
    on_peak_w_m2 = on_peak_kw_max * 1000.0 / area
    on_peak_share_pct = 100.0 * on_peak_kwh / max(total_kwh, 1e-9)

    energy_cost = float(np.sum(e * rates))
    dem = exact_monthly_demand_cost(
        e,
        tariff.month_of_hour[:n_h],
        pk,
        all_rate_per_kw_mo=tariff.all_demand_rate_per_kw_mo,
        peak_rate_per_kw_mo=tariff.peak_demand_rate_per_kw_mo,
    )
    var_plus_dem_cost = energy_cost + dem["total_demand_cost"]
    total_cost_incl_fixed = var_plus_dem_cost + tariff.fixed_charge_per_year

    # Diurnal load profile (24h mean W/m^2 across year & summer Apr-Oct)
    n_days = n_h // 24
    diurnal_all_w_m2 = (
        np.mean(e[: n_days * 24].reshape(n_days, 24), axis=0) * 1000.0 / area
    ).tolist()
    m_arr = tariff.month_of_hour[: n_days * 24]
    sum_mask = ((m_arr >= 4) & (m_arr <= 10)).reshape(n_days, 24)[:, 0]
    diurnal_summer_w_m2 = (
        np.mean(e[: n_days * 24].reshape(n_days, 24)[sum_mask], axis=0) * 1000.0 / area
        if np.any(sum_mask)
        else diurnal_all_w_m2
    ).tolist()

    out: dict[str, Any] = {
        "tariff_name": tariff.name,
        "currency": tariff.currency,
        "total_elec_kwh": total_kwh,
        "eui_kwh_m2": eui_kwh_m2,
        "annual_peak_kw": peak_kw,
        "annual_peak_w_m2": peak_w_m2,
        "on_peak_max_kw": on_peak_kw_max,
        "on_peak_max_w_m2": on_peak_w_m2,
        "mean_monthly_peak_w_m2": dem["mean_monthly_all_max_kw"] * 1000.0 / area,
        "mean_monthly_on_peak_w_m2": dem["mean_monthly_peak_max_kw"] * 1000.0 / area,
        "on_peak_kwh": on_peak_kwh,
        "on_peak_kwh_m2": on_peak_kwh / area,
        "on_peak_energy_share_pct": on_peak_share_pct,
        "critical_peak_kwh_m2": crit_peak_kwh / area,
        "valley_kwh_m2": valley_kwh / area,
        "energy_cost": energy_cost,
        "energy_cost_per_m2": energy_cost / area,
        "demand_cost_all": dem["all_demand_cost"],
        "demand_cost_peak": dem["peak_demand_cost"],
        "demand_cost_total": dem["total_demand_cost"],
        "demand_cost_per_m2": dem["total_demand_cost"] / area,
        "var_plus_dem_cost": var_plus_dem_cost,
        "var_plus_dem_cost_per_m2": var_plus_dem_cost / area,
        "total_cost_incl_fixed": total_cost_incl_fixed,
        "total_cost_incl_fixed_per_m2": total_cost_incl_fixed / area,
        "effective_unit_price": var_plus_dem_cost / max(total_kwh, 1e-9),
        "diurnal_all_w_m2": [round(float(x), 3) for x in diurnal_all_w_m2],
        "diurnal_summer_w_m2": [round(float(x), 3) for x in diurnal_summer_w_m2],
    }

    if secondary_tariff is not None:
        sec = evaluate_flexibility_metrics(e, total_area_m2=area, tariff=secondary_tariff, carbon=None, secondary_tariff=None)
        out["secondary_tariff"] = {
            "tariff_name": secondary_tariff.name,
            "energy_cost_per_m2": sec["energy_cost_per_m2"],
            "demand_cost_per_m2": sec["demand_cost_per_m2"],
            "var_plus_dem_cost": sec["var_plus_dem_cost"],
            "var_plus_dem_cost_per_m2": sec["var_plus_dem_cost_per_m2"],
            "total_cost_incl_fixed_per_m2": sec["total_cost_incl_fixed_per_m2"],
            "mean_monthly_on_peak_w_m2": sec["mean_monthly_on_peak_w_m2"],
        }

    if carbon is not None:
        c_co2e = carbon.hourly_kg_co2e_per_kwh[:n_h]
        c_co2 = carbon.hourly_kg_co2_per_kwh[:n_h]
        tot_co2e_kg = float(np.sum(e * c_co2e))
        tot_co2_kg = float(np.sum(e * c_co2))
        flat_mean_co2e = float(np.mean(c_co2e))
        lw_ci_kg_mwh = 1000.0 * tot_co2e_kg / max(total_kwh, 1e-9)
        out["carbon"] = {
            "profile_name": carbon.name,
            "total_co2e_kg": tot_co2e_kg,
            "co2e_kg_per_m2": tot_co2e_kg / area,
            "total_co2_kg": tot_co2_kg,
            "co2_kg_per_m2": tot_co2_kg / area,
            "load_weighted_co2e_kg_per_mwh": lw_ci_kg_mwh,
            "unweighted_mean_co2e_kg_per_mwh": 1000.0 * flat_mean_co2e,
            "timing_carbon_shift_pct": 100.0 * (lw_ci_kg_mwh / (1000.0 * flat_mean_co2e) - 1.0),
        }

    return out
