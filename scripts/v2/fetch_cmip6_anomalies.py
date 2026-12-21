#!/usr/bin/env python3
"""Fetch official World Bank CCKP CMIP6-x0.25 (NASA NEX-GDDP-CMIP6) 2040-2059 monthly anomalies.

Uses HTTP Byte-Range requests against the public, CC0-licensed World Bank Climate Change Knowledge
Portal AWS S3 archive (``https://wbg-cckp.s3.amazonaws.com/data/cmip6-x0.25/``; DOI:
``https://doi.org/10.57966/b54h-7s87``; downscaling method: Thrasher et al., 2022, *Sci. Data*
9:262, ``https://doi.org/10.1038/s41597-022-01393-4``).

Reads classic NetCDF-3 (``CDF\\x01``) headers and exact 0.25 deg x 0.25 deg city grid cells without
requiring external NetCDF libraries or downloading full ~100 MB global grids. Saves a deterministic,
fully traceable JSON registry to ``configs/cmip6_2050_anomalies.json``.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import struct
import sys
from typing import Any
from urllib.parse import urlparse

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

S3_HOST = "wbg-cckp.s3.amazonaws.com"
S3_BASE = f"https://{S3_HOST}/data/cmip6-x0.25"

# Exact station coordinates from results_summary/S4.1/matrix_results.json (epw_registry)
S46_CITIES: dict[str, dict[str, Any]] = {
    "singapore": {"lat": 1.37, "lon": 103.98, "wmo": "486980", "koppen": "Af", "regime": "Equatorial hot-humid"},
    "guangzhou": {"lat": 23.17, "lon": 113.33, "wmo": "592870", "koppen": "Cwa", "regime": "Monsoon subtropical hot-humid"},
    "tampa": {"lat": 27.97, "lon": -82.53, "wmo": "722110", "koppen": "Cfa", "regime": "Humid subtropical hot-humid"},
    "amsterdam": {"lat": 52.30, "lon": 4.77, "wmo": "062400", "koppen": "Cfb", "regime": "Temperate oceanic"},
    "chicago": {"lat": 41.98, "lon": -87.92, "wmo": "725300", "koppen": "Dfa", "regime": "Cold continental"},
    "golden": {"lat": 39.74, "lon": -105.18, "wmo": "724666", "koppen": "BSk", "regime": "Semi-arid highland"},
}

SCENARIOS: tuple[str, ...] = ("ssp245", "ssp585")
VARIABLES: tuple[str, ...] = ("tas", "tasmax", "tasmin", "hurs", "rsds", "rlds")
SPREAD_VARIABLES: tuple[str, ...] = ("tas", "hurs")
HORIZON = "2040-2059"
REF_PERIOD = "1995-2014"


def _http_range_get(conn: http.client.HTTPSConnection, path: str, start: int, end: int) -> tuple[bytes, dict[str, str]]:
    conn.request("GET", path, headers={"Range": f"bytes={start}-{end}", "User-Agent": "HC-Art-Museums-S4.6/1.0"})
    resp = conn.getresponse()
    body = resp.read()
    if resp.status not in (200, 206):
        raise RuntimeError(f"HTTP {resp.status} for {path} bytes={start}-{end}")
    hdrs = {k.lower(): v for k, v in resp.getheaders()}
    return body, hdrs


def _parse_nc3_header(buf: bytes) -> dict[str, Any]:
    if buf[:4] != b"CDF\x01":
        raise ValueError(f"Expected classic NetCDF-3 (CDF\\x01), got {buf[:4]!r}")
    pos = 4
    numrecs = struct.unpack(">I", buf[pos : pos + 4])[0]
    pos += 4

    def rd_u32() -> int:
        nonlocal pos
        v = struct.unpack(">I", buf[pos : pos + 4])[0]
        pos += 4
        return v

    def rd_str() -> str:
        nonlocal pos
        n = rd_u32()
        s = buf[pos : pos + n].decode("utf-8", errors="replace")
        pos += (n + 3) & ~3
        return s

    def rd_attrs() -> dict[str, Any]:
        nonlocal pos
        tag = rd_u32()
        if tag == 0:
            rd_u32()
            return {}
        if tag != 12:
            raise ValueError(f"Unexpected NetCDF-3 attr tag {tag}")
        nelems = rd_u32()
        out: dict[str, Any] = {}
        sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 4, 6: 8}
        for _ in range(nelems):
            name = rd_str()
            nc_type = rd_u32()
            cnt = rd_u32()
            nbytes = cnt * sizes[nc_type]
            raw = buf[pos : pos + nbytes]
            pos += (nbytes + 3) & ~3
            if nc_type == 2:
                out[name] = raw.decode("utf-8", errors="replace").rstrip("\x00")
            elif nc_type == 5:
                out[name] = struct.unpack(f">{cnt}f", raw)
            elif nc_type == 6:
                out[name] = struct.unpack(f">{cnt}d", raw)
            elif nc_type == 4:
                out[name] = struct.unpack(f">{cnt}i", raw)
        return out

    tag = rd_u32()
    ndims = rd_u32()
    dims = [(rd_str(), rd_u32()) for _ in range(ndims)] if tag == 10 else []
    gattrs = rd_attrs()

    tag = rd_u32()
    nvars = rd_u32()
    vinfo: dict[str, dict[str, Any]] = {}
    rec_stride = 0
    for _ in range(nvars):
        vn = rd_str()
        vnd = rd_u32()
        dids = [rd_u32() for _ in range(vnd)]
        va = rd_attrs()
        vt = rd_u32()
        vs = rd_u32()
        vb = rd_u32()
        vdims = [dims[i] for i in dids]
        is_rec = bool(vdims and vdims[0][1] == 0)
        if is_rec:
            rec_stride += vs
        vinfo[vn] = {"dims": vdims, "type": vt, "vsize": vs, "begin": vb, "attrs": va, "is_rec": is_rec}

    lat_v, lon_v = vinfo["lat"], vinfo["lon"]
    lats = np.frombuffer(buf[lat_v["begin"] : lat_v["begin"] + lat_v["vsize"]], dtype=">f4").astype(np.float64)
    lons = np.frombuffer(buf[lon_v["begin"] : lon_v["begin"] + lon_v["vsize"]], dtype=">f4").astype(np.float64)
    return {
        "numrecs": numrecs,
        "rec_stride": rec_stride,
        "lats": lats,
        "lons": lons,
        "gattrs": gattrs,
        "vars": vinfo,
    }


def _fetch_file_cities(var: str, scen: str, stat: str) -> tuple[str, dict[str, Any]]:
    rel = f"{var}/ensemble-all-{scen}/anomaly-{var}-monthly-mean_cmip6-x0.25_ensemble-all-{scen}_climatology_{stat}_{HORIZON}.nc"
    url = f"{S3_BASE}/{rel}"
    path = urlparse(url).path
    conn = http.client.HTTPSConnection(S3_HOST, timeout=25)
    try:
        hdr_bytes, hdrs = _http_range_get(conn, path, 0, 65535)
        meta = _parse_nc3_header(hdr_bytes)
        vname = f"anomaly-{var}-monthly-mean"
        v = meta["vars"][vname]
        lats, lons = meta["lats"], meta["lons"]
        nlat, nlon = len(lats), len(lons)
        fill_val = float(v["attrs"].get("_FillValue", (1e20,))[0])
        numrecs = int(meta["numrecs"])
        rec_stride = int(meta["rec_stride"])
        assert numrecs == 12, f"Expected 12 months, got {numrecs} in {rel}"

        city_out: dict[str, Any] = {}
        for cname, cinfo in S46_CITIES.items():
            clat, clon = float(cinfo["lat"]), float(cinfo["lon"])
            qlon = clon if float(lons.min()) < 0.0 else (clon % 360.0)
            ilat0 = int(np.argmin(np.abs(lats - clat)))
            ilon0 = int(np.argmin(np.abs(lons - qlon)))

            # Read a 3x3 patch around (ilat0, ilon0) per month to handle any ocean FillValue on coastal cities
            candidates: list[tuple[float, int, int]] = []
            for dlat in (-1, 0, 1):
                for dlon in (-1, 0, 1):
                    il = max(0, min(nlat - 1, ilat0 + dlat))
                    io = (ilon0 + dlon) % nlon
                    dist2 = (float(lats[il]) - clat) ** 2 + ((float(lons[io]) - qlon) * np.cos(np.deg2rad(clat))) ** 2
                    candidates.append((dist2, il, io))
            candidates.sort()

            chosen: tuple[int, int, list[float]] | None = None
            for _, il, io in candidates:
                # Check month 0 first before fetching all 12 months
                off0 = v["begin"] + (il * nlon + io) * 4
                b0, _ = _http_range_get(conn, path, off0, off0 + 3)
                val0 = float(struct.unpack(">f", b0)[0])
                if not np.isfinite(val0) or abs(val0) > 1e10 or abs(val0 - fill_val) < 1e-3:
                    continue
                vals = [val0]
                valid = True
                for m in range(1, 12):
                    off = v["begin"] + m * rec_stride + (il * nlon + io) * 4
                    bm, _ = _http_range_get(conn, path, off, off + 3)
                    vm = float(struct.unpack(">f", bm)[0])
                    if not np.isfinite(vm) or abs(vm) > 1e10 or abs(vm - fill_val) < 1e-3:
                        valid = False
                        break
                    vals.append(vm)
                if valid:
                    chosen = (il, io, vals)
                    break

            if chosen is None:
                raise RuntimeError(f"All 3x3 cells are FillValue for {cname} in {rel}")
            il, io, vals = chosen
            city_out[cname] = {
                "grid_lat": round(float(lats[il]), 4),
                "grid_lon": round(float(lons[io]), 4),
                "nearest_cell_used": bool(il == ilat0 and io == ilon0),
                "monthly": [round(float(x), 4) for x in vals],
                "annual_mean": round(float(np.mean(vals)), 4),
            }

        file_meta = {
            "url": url,
            "variable": vname,
            "units": v["attrs"].get("units", ""),
            "long_name": v["attrs"].get("long_name", ""),
            "etag": hdrs.get("etag", "").strip('"'),
            "last_modified": hdrs.get("last-modified", ""),
            "content_range": hdrs.get("content-range", ""),
            "creation_date": meta["gattrs"].get("creation_date", ""),
            "cmor_version": meta["gattrs"].get("cmor_version", ""),
            "nominal_resolution": meta["gattrs"].get("nominal_resolution", ""),
        }
        return f"{scen}__{var}__{stat}", {"meta": file_meta, "cities": city_out}
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch WBG CCKP CMIP6-x0.25 2040-2059 monthly anomalies for S4.6.")
    ap.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "configs" / "cmip6_2050_anomalies.json",
        help="Output JSON path",
    )
    args = ap.parse_args(argv)

    tasks: list[tuple[str, str, str]] = []
    for scen in SCENARIOS:
        for var in VARIABLES:
            tasks.append((var, scen, "median"))
        for var in SPREAD_VARIABLES:
            tasks.append((var, scen, "p10"))
            tasks.append((var, scen, "p90"))

    print(f"Fetching {len(tasks)} CMIP6-x0.25 NetCDF-3 slices via HTTP Byte-Range...", flush=True)
    fetched: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_fetch_file_cities, var, scen, stat) for var, scen, stat in tasks]
        for fut in futs:
            k, payload = fut.result()
            fetched[k] = payload
            s_sgp = payload["cities"]["singapore"]["annual_mean"]
            s_chi = payload["cities"]["chicago"]["annual_mean"]
            print(f"  OK {k:24s} ({payload['meta']['units']:7s}): SGP={s_sgp:+.3f}, CHI={s_chi:+.3f}", flush=True)

    # Assemble clean scenario -> city -> variable structure
    anomalies: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in SCENARIOS}
    source_files: dict[str, Any] = {}
    for k, payload in sorted(fetched.items()):
        source_files[k] = payload["meta"]

    for scen in SCENARIOS:
        for cname, cinfo in S46_CITIES.items():
            c_entry: dict[str, Any] = {
                "station_lat": cinfo["lat"],
                "station_lon": cinfo["lon"],
                "wmo": cinfo["wmo"],
                "koppen": cinfo["koppen"],
                "regime": cinfo["regime"],
                "grid_lat": fetched[f"{scen}__tas__median"]["cities"][cname]["grid_lat"],
                "grid_lon": fetched[f"{scen}__tas__median"]["cities"][cname]["grid_lon"],
                "median": {},
                "p10": {},
                "p90": {},
            }
            for var in VARIABLES:
                cd = fetched[f"{scen}__{var}__median"]["cities"][cname]
                c_entry["median"][var] = {
                    "units": fetched[f"{scen}__{var}__median"]["meta"]["units"],
                    "monthly": cd["monthly"],
                    "annual_mean": cd["annual_mean"],
                    "grid_lat": cd["grid_lat"],
                    "grid_lon": cd["grid_lon"],
                    "nearest_cell_used": cd["nearest_cell_used"],
                }
            for var in SPREAD_VARIABLES:
                for stat in ("p10", "p90"):
                    cd = fetched[f"{scen}__{var}__{stat}"]["cities"][cname]
                    c_entry[stat][var] = {
                        "units": fetched[f"{scen}__{var}__{stat}"]["meta"]["units"],
                        "monthly": cd["monthly"],
                        "annual_mean": cd["annual_mean"],
                    }
            anomalies[scen][cname] = c_entry

    out_doc = {
        "schema_version": "s46_cmip6_v1",
        "fetched_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provenance": {
            "dataset": "World Bank Climate Change Knowledge Portal: Projected Climate Data, CMIP6 0.25-Degree (CMIP6-x0.25)",
            "doi": "https://doi.org/10.57966/b54h-7s87",
            "portal_url": "https://climateknowledgeportal.worldbank.org",
            "s3_prefix": S3_BASE,
            "license": "Creative Commons Zero (CC0) / CMIP6 Terms of Use",
            "downscaling_reference": "Thrasher, B., Wang, W., Michaelis, A., Melton, F., Lee, T., & Nemani, R. (2022). NASA Global Daily Downscaled Projections, CMIP6. Scientific Data, 9, 262. https://doi.org/10.1038/s41597-022-01393-4",
            "cmip6_reference": "Eyring, V., et al. (2016). Overview of the Coupled Model Intercomparison Project Phase 6 (CMIP6) experimental design and organization. Geosci. Model Dev., 9, 1937-1958. https://doi.org/10.5194/gmd-9-1937-2016",
            "scenariomip_reference": "O'Neill, B. C., et al. (2016). The Scenario Model Intercomparison Project (ScenarioMIP) for CMIP6. Geosci. Model Dev., 9, 3461-3482. https://doi.org/10.5194/gmd-9-3461-2016",
            "morphing_reference": "Belcher, S. E., Hacker, J. N., & Powell, D. S. (2005). Constructing design weather data for future climates. Building Services Engineering Research and Technology, 26(1), 49-61. https://doi.org/10.1191/0143624405bt112oa",
            "ensemble": "CMIP6 multi-model ensemble-all (median; plus p10/p90 spread for tas and hurs)",
            "spatial_resolution": "0.25 deg x 0.25 deg (~25 km)",
            "future_horizon": HORIZON,
            "reference_period": REF_PERIOD,
            "scenarios": {
                "ssp245": "SSP2-4.5 (Middle of the Road / intermediate GHG emissions)",
                "ssp585": "SSP5-8.5 (Fossil-fueled Development / very high GHG emissions)",
            },
        },
        "source_files": source_files,
        "anomalies": anomalies,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out_doc, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({args.out.stat().st_size:,} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
