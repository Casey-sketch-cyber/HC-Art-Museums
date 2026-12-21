"""Future weather EPW morphing module (Belcher et al., 2005; CMIP6-x0.25 anomalies).

Implements the standard building-simulation morphing methodology of:
    Belcher, S. E., Hacker, J. N., & Powell, D. S. (2005). Constructing design weather data for
    future climates. *Building Services Engineering Research and Technology*, 26(1), 49-61.
    https://doi.org/10.1191/0143624405bt112oa

Paired with CMIP6 multi-model ensemble 0.25-deg monthly anomalies (2040-2059 relative to 1995-2014)
from the World Bank Climate Change Knowledge Portal (DOI: 10.57966/b54h-7s87, derived from NASA
NEX-GDDP-CMIP6, Thrasher et al., 2022, *Sci. Data* 9:262).

Operations applied per calendar month ``m in {1..12}``:
  1. **Dry-bulb temperature** (Belcher et al. 2005 Eqs. 5-6, shift + stretch):
     ``T(t) = T_0(t) + dT_mean,m + alpha_T,m * (T_0(t) - <T_0>_m)``,
     where ``alpha_T,m = (dT_max,m - dT_min,m) / (<T_0,max>_m - <T_0,min>_m)`` preserves BOTH the
     projected monthly mean warming ``dT_mean,m`` AND the projected diurnal temperature range
     change ``dT_max,m - dT_min,m``.
  2. **Relative humidity & dew point** (additive shift on ``hurs`` percentage points, clipped to
     ``[1%, 100%]``, followed by exact Magnus dew-point inversion from morphed ``(T, RH)``):
     ``RH(t) = clip(RH_0(t) + dRH_m, 1.0, 100.0)`` and ``T_dp(t) = dew_point_from_temp_rh(T, RH)``.
     Because ``T`` warms while ``RH`` changes only modestly, outdoor specific humidity ``W``
     increases naturally in line with Clausius-Clapeyron moistening.
  3. **Shortwave solar radiation (GHI, DNI, DHI)** (Belcher et al. 2005 Eq. 7, stretch):
     ``I(t) = alpha_I,m * I_0(t)``, where ``alpha_I,m = max(0.5, 1.0 + dRSDS_m / <GHI_0>_m)``.
     Night hours remain strictly zero and monthly mean GHI shifts by exactly ``dRSDS_m`` [W/m2].
  4. **Horizontal infrared radiation (sky longwave)** (additive shift when present and valid):
     ``IR(t) = max(0.0, IR_0(t) + dRLDS_m)`` (if column 12 is not missing ``9999``).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from .psychro import MAGNUS_B, MAGNUS_C_C, humidity_ratio_from_temp_rh

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CMIP6_ANOMALIES_PATH = REPO_ROOT / "configs" / "cmip6_2050_anomalies.json"

# EPW 0-indexed data column indices
COL_MONTH = 1
COL_DAY = 2
COL_HOUR = 3
COL_DRY_BULB = 6
COL_DEW_POINT = 7
COL_REL_HUM = 8
COL_PRESSURE = 9
COL_EXT_DNI = 11
COL_HORIZ_IR = 12
COL_GHI = 13
COL_DNI = 14
COL_DHI = 15

EPW_MISSING_IR = 9900.0
EPW_MISSING_RAD = 9900.0


@dataclass(frozen=True)
class MonthlyClimateAnomalies:
    """12-month projected climate change anomalies (Jan..Dec) for one city & scenario."""

    city: str
    scenario: str
    horizon: str
    reference_period: str
    d_tas_c: np.ndarray        # (12,) degC
    d_tasmax_c: np.ndarray     # (12,) degC
    d_tasmin_c: np.ndarray     # (12,) degC
    d_hurs_pct: np.ndarray     # (12,) percentage points (% RH)
    d_rsds_w_m2: np.ndarray    # (12,) W/m2
    d_rlds_w_m2: np.ndarray | None = None  # (12,) W/m2 (optional)
    source_doi: str = "https://doi.org/10.57966/b54h-7s87"
    grid_lat: float | None = None
    grid_lon: float | None = None

    def validate(self) -> None:
        for name, arr in (
            ("d_tas_c", self.d_tas_c),
            ("d_tasmax_c", self.d_tasmax_c),
            ("d_tasmin_c", self.d_tasmin_c),
            ("d_hurs_pct", self.d_hurs_pct),
            ("d_rsds_w_m2", self.d_rsds_w_m2),
        ):
            if arr.shape != (12,) or not np.all(np.isfinite(arr)):
                raise ValueError(f"Monthly anomaly '{name}' must be finite shape (12,), got {arr.shape}")
        if self.d_rlds_w_m2 is not None:
            if self.d_rlds_w_m2.shape != (12,) or not np.all(np.isfinite(self.d_rlds_w_m2)):
                raise ValueError("Monthly anomaly 'd_rlds_w_m2' must be finite shape (12,)")


def load_cmip6_anomalies(
    city: str,
    scenario: str,
    *,
    anomalies_path: str | Path | None = None,
    stat: str = "median",
) -> MonthlyClimateAnomalies:
    """Load registered CMIP6-x0.25 monthly anomalies for ``(city, scenario)``."""
    path = Path(anomalies_path) if anomalies_path is not None else DEFAULT_CMIP6_ANOMALIES_PATH
    doc = json.loads(path.read_text(encoding="utf-8"))
    prov = doc["provenance"]
    entry = doc["anomalies"][scenario][city]
    med = entry["median"]

    def _arr(var: str) -> np.ndarray:
        if stat in ("p10", "p90") and var in entry.get(stat, {}):
            return np.asarray(entry[stat][var]["monthly"], dtype=np.float64)
        return np.asarray(med[var]["monthly"], dtype=np.float64)

    d_rlds = _arr("rlds") if "rlds" in med else None
    out = MonthlyClimateAnomalies(
        city=city,
        scenario=scenario,
        horizon=str(prov["future_horizon"]),
        reference_period=str(prov["reference_period"]),
        d_tas_c=_arr("tas"),
        d_tasmax_c=_arr("tasmax"),
        d_tasmin_c=_arr("tasmin"),
        d_hurs_pct=_arr("hurs"),
        d_rsds_w_m2=_arr("rsds"),
        d_rlds_w_m2=d_rlds,
        source_doi=str(prov["doi"]),
        grid_lat=float(entry["grid_lat"]),
        grid_lon=float(entry["grid_lon"]),
    )
    out.validate()
    return out


def dew_point_from_temp_rh(temp_c: np.ndarray, rh_percent: np.ndarray) -> np.ndarray:
    """Exact Alduchov-Eskridge (1996) Magnus dew-point inversion [degC] with ``T_dp <= T``."""
    t_c = np.asarray(temp_c, dtype=np.float64)
    rh = np.clip(np.asarray(rh_percent, dtype=np.float64), 1.0, 100.0)
    gamma = np.log(rh / 100.0) + (MAGNUS_B * t_c) / (MAGNUS_C_C + t_c)
    t_dp = (MAGNUS_C_C * gamma) / (MAGNUS_B - gamma)
    return np.minimum(t_dp, t_c)


def morph_hourly_arrays(
    months: np.ndarray,
    t_db_0: np.ndarray,
    rh_0: np.ndarray,
    ghi_0: np.ndarray,
    dni_0: np.ndarray,
    dhi_0: np.ndarray,
    anomalies: MonthlyClimateAnomalies,
    *,
    horiz_ir_0: np.ndarray | None = None,
    ext_dni: np.ndarray | None = None,
) -> dict[str, Any]:
    """Apply Belcher et al. (2005) monthly shift-and-stretch morphing to hourly weather arrays.

    Parameters
    ----------
    months : (T,) int array in 1..12
    t_db_0 : (T,) baseline hourly dry-bulb temperature [degC]
    rh_0   : (T,) baseline hourly relative humidity [%]
    ghi_0, dni_0, dhi_0 : (T,) baseline hourly solar irradiance [W/m2 == Wh/m2]
    anomalies : 12-month CMIP6 climate change anomalies
    horiz_ir_0 : optional (T,) horizontal infrared radiation intensity [Wh/m2]
    ext_dni    : optional (T,) extraterrestrial direct normal radiation [Wh/m2] (cap for DNI)
    """
    anomalies.validate()
    months = np.asarray(months, dtype=np.int32)
    t_db_0 = np.asarray(t_db_0, dtype=np.float64)
    rh_0 = np.asarray(rh_0, dtype=np.float64)
    ghi_0 = np.asarray(ghi_0, dtype=np.float64)
    dni_0 = np.asarray(dni_0, dtype=np.float64)
    dhi_0 = np.asarray(dhi_0, dtype=np.float64)

    t_db = t_db_0.copy()
    rh = rh_0.copy()
    ghi = ghi_0.copy()
    dni = dni_0.copy()
    dhi = dhi_0.copy()
    horiz_ir = None if horiz_ir_0 is None else np.asarray(horiz_ir_0, dtype=np.float64).copy()

    alpha_t_monthly = np.zeros(12, dtype=np.float64)
    alpha_i_monthly = np.ones(12, dtype=np.float64)

    for m_idx in range(12):
        mask = months == (m_idx + 1)
        if not np.any(mask):
            continue

        # 1. Dry-bulb temperature: Belcher et al. (2005) Eqs. 5-6 (shift + stretch)
        t_m = t_db_0[mask]
        t_mean_0 = float(np.mean(t_m))
        n_m = int(t_m.shape[0])
        if n_m >= 24 and n_m % 24 == 0:
            daily_t = t_m.reshape(-1, 24)
            dtr_0 = float(np.mean(np.max(daily_t, axis=1) - np.min(daily_t, axis=1)))
        else:
            dtr_0 = float(np.max(t_m) - np.min(t_m))

        d_dtr = float(anomalies.d_tasmax_c[m_idx] - anomalies.d_tasmin_c[m_idx])
        if dtr_0 > 0.5:
            alpha_t = float(np.clip(d_dtr / dtr_0, -0.5, 0.5))
        else:
            alpha_t = 0.0
        alpha_t_monthly[m_idx] = alpha_t
        t_db[mask] = t_m + float(anomalies.d_tas_c[m_idx]) + alpha_t * (t_m - t_mean_0)

        # 2. Relative humidity: monthly percentage-point shift, clipped to [1%, 100%]
        rh[mask] = np.clip(rh_0[mask] + float(anomalies.d_hurs_pct[m_idx]), 1.0, 100.0)

        # 3. Shortwave solar radiation: Belcher et al. (2005) Eq. 7 fractional stretch
        g_m = ghi_0[mask]
        valid_g = g_m < EPW_MISSING_RAD
        g_mean_0 = float(np.mean(g_m[valid_g])) if np.any(valid_g) else 0.0
        if g_mean_0 > 5.0:
            alpha_i = float(np.clip(1.0 + float(anomalies.d_rsds_w_m2[m_idx]) / g_mean_0, 0.5, 1.5))
        else:
            alpha_i = 1.0
        alpha_i_monthly[m_idx] = alpha_i

        idx_m = np.where(mask)[0]
        vg = ghi_0[idx_m] < EPW_MISSING_RAD
        vd = dni_0[idx_m] < EPW_MISSING_RAD
        vf = dhi_0[idx_m] < EPW_MISSING_RAD
        ghi[idx_m[vg]] = np.maximum(0.0, ghi_0[idx_m[vg]] * alpha_i)
        dni_scaled = np.maximum(0.0, dni_0[idx_m[vd]] * alpha_i)
        if ext_dni is not None:
            ed = np.asarray(ext_dni, dtype=np.float64)[idx_m[vd]]
            valid_ed = (ed > 0.0) & (ed < EPW_MISSING_RAD)
            dni_scaled = np.where(valid_ed, np.minimum(dni_scaled, ed), np.minimum(dni_scaled, 1367.0))
        else:
            dni_scaled = np.minimum(dni_scaled, 1367.0)
        dni[idx_m[vd]] = dni_scaled
        dhi[idx_m[vf]] = np.maximum(0.0, dhi_0[idx_m[vf]] * alpha_i)

        # 4. Horizontal infrared (sky longwave): additive shift when valid
        if horiz_ir is not None and anomalies.d_rlds_w_m2 is not None:
            ir_m = horiz_ir[idx_m]
            vir = (ir_m > 0.0) & (ir_m < EPW_MISSING_IR)
            horiz_ir[idx_m[vir]] = np.maximum(0.0, ir_m[vir] + float(anomalies.d_rlds_w_m2[m_idx]))

    # Recompute dew-point temperature analytically from morphed (T_db, RH)
    t_dp = dew_point_from_temp_rh(t_db, rh)

    return {
        "t_db_c": t_db,
        "t_dp_c": t_dp,
        "rh_percent": rh,
        "ghi_w_m2": ghi,
        "dni_w_m2": dni,
        "dhi_w_m2": dhi,
        "horiz_ir_w_m2": horiz_ir,
        "alpha_t_monthly": alpha_t_monthly,
        "alpha_i_monthly": alpha_i_monthly,
    }


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def morph_epw_file(
    baseline_epw: str | Path,
    out_epw: str | Path,
    anomalies: MonthlyClimateAnomalies,
) -> dict[str, Any]:
    """Read a baseline ``.epw`` file, morph hourly columns per Belcher et al. (2005), and write ``out_epw``.

    Returns a complete provenance & meteorological verification summary dictionary.
    """
    src_path = Path(baseline_epw)
    dst_path = Path(out_epw)
    lines = src_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 9:
        raise ValueError(f"EPW file '{src_path}' has fewer than 9 lines.")

    header = list(lines[:8])
    rows = [ln.split(",") for ln in lines[8:] if ln.strip()]
    n_h = len(rows)

    months = np.array([int(r[COL_MONTH]) for r in rows], dtype=np.int32)
    t_db_0 = np.array([float(r[COL_DRY_BULB]) for r in rows], dtype=np.float64)
    rh_0 = np.array([float(r[COL_REL_HUM]) for r in rows], dtype=np.float64)
    p_atm = np.array([float(r[COL_PRESSURE]) for r in rows], dtype=np.float64)
    ext_dni = np.array([float(r[COL_EXT_DNI]) for r in rows], dtype=np.float64)
    ir_0 = np.array([float(r[COL_HORIZ_IR]) for r in rows], dtype=np.float64)
    ghi_0 = np.array([float(r[COL_GHI]) for r in rows], dtype=np.float64)
    dni_0 = np.array([float(r[COL_DNI]) for r in rows], dtype=np.float64)
    dhi_0 = np.array([float(r[COL_DHI]) for r in rows], dtype=np.float64)

    morphed = morph_hourly_arrays(
        months,
        t_db_0,
        rh_0,
        ghi_0,
        dni_0,
        dhi_0,
        anomalies,
        horiz_ir_0=ir_0,
        ext_dni=ext_dni,
    )

    t_db = morphed["t_db_c"]
    t_dp = morphed["t_dp_c"]
    rh = morphed["rh_percent"]
    ghi = morphed["ghi_w_m2"]
    dni = morphed["dni_w_m2"]
    dhi = morphed["dhi_w_m2"]
    ir_new = morphed["horiz_ir_w_m2"]

    # Stamp provenance into COMMENTS 1 (line index 5) without breaking EPW 8-line header structure
    stamp = (
        f"Morphed for S4.6 ({anomalies.scenario.upper()} {anomalies.horizon} vs {anomalies.reference_period}) "
        f"via Belcher et al. (2005) using WBG CCKP CMIP6-x0.25 ({anomalies.source_doi})"
    )
    if header[5].upper().startswith("COMMENTS 1"):
        header[5] = f"{header[5]} | {stamp}"
    else:
        header[5] = f"COMMENTS 1,{stamp}"

    out_lines = list(header)
    for i, r in enumerate(rows):
        cols = list(r)
        cols[COL_DRY_BULB] = f"{t_db[i]:.2f}"
        cols[COL_DEW_POINT] = f"{t_dp[i]:.2f}"
        cols[COL_REL_HUM] = f"{int(round(float(rh[i]))):d}"
        if ir_new is not None and float(ir_0[i]) < EPW_MISSING_IR:
            cols[COL_HORIZ_IR] = f"{int(round(float(ir_new[i]))):d}"
        if float(ghi_0[i]) < EPW_MISSING_RAD:
            cols[COL_GHI] = f"{int(round(float(ghi[i]))):d}"
        if float(dni_0[i]) < EPW_MISSING_RAD:
            cols[COL_DNI] = f"{int(round(float(dni[i]))):d}"
        if float(dhi_0[i]) < EPW_MISSING_RAD:
            cols[COL_DHI] = f"{int(round(float(dhi[i]))):d}"
        out_lines.append(",".join(cols))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    p_mean = float(np.mean(p_atm))
    w_0 = np.asarray(humidity_ratio_from_temp_rh(t_db_0, rh_0, p_mean), dtype=np.float64)
    w_1 = np.asarray(humidity_ratio_from_temp_rh(t_db, np.round(rh), p_mean), dtype=np.float64)

    return {
        "city": anomalies.city,
        "scenario": anomalies.scenario,
        "horizon": anomalies.horizon,
        "reference_period": anomalies.reference_period,
        "baseline_filename": src_path.name,
        "baseline_sha256": _file_sha256(src_path),
        "morphed_filename": dst_path.name,
        "morphed_sha256": _file_sha256(dst_path),
        "n_hours": n_h,
        "grid_lat": anomalies.grid_lat,
        "grid_lon": anomalies.grid_lon,
        "t_mean_baseline_c": round(float(np.mean(t_db_0)), 2),
        "t_mean_future_c": round(float(np.mean(t_db)), 2),
        "delta_t_mean_c": round(float(np.mean(t_db) - np.mean(t_db_0)), 2),
        "t_max_baseline_c": round(float(np.max(t_db_0)), 2),
        "t_max_future_c": round(float(np.max(t_db)), 2),
        "t_min_baseline_c": round(float(np.min(t_db_0)), 2),
        "t_min_future_c": round(float(np.min(t_db)), 2),
        "rh_mean_baseline_pct": round(float(np.mean(rh_0)), 2),
        "rh_mean_future_pct": round(float(np.mean(np.round(rh))), 2),
        "delta_rh_mean_pct": round(float(np.mean(np.round(rh)) - np.mean(rh_0)), 2),
        "w_mean_baseline_g_kg": round(float(np.mean(w_0) * 1000.0), 3),
        "w_mean_future_g_kg": round(float(np.mean(w_1) * 1000.0), 3),
        "delta_w_mean_pct": round(float(100.0 * (np.mean(w_1) - np.mean(w_0)) / max(float(np.mean(w_0)), 1e-9)), 2),
        "ghi_mean_baseline_w_m2": round(float(np.mean(ghi_0[ghi_0 < EPW_MISSING_RAD])), 2),
        "ghi_mean_future_w_m2": round(float(np.mean(np.round(ghi[ghi_0 < EPW_MISSING_RAD]))), 2),
        "alpha_t_monthly": [round(float(x), 4) for x in morphed["alpha_t_monthly"]],
        "alpha_i_monthly": [round(float(x), 4) for x in morphed["alpha_i_monthly"]],
    }
