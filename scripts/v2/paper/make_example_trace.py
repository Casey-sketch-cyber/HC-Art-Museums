#!/usr/bin/env python3
"""Example for Figure 3A: measured gallery RH and the calculated object response.

Input is one logger of the public Vienna data set (Zenodo 14233429, CC BY 4.0; download it with
``scripts/data/fetch_D1.py``). Air temperature and RH are measured. The object response is
calculated with the object model used in the paper (``configs/objects.yaml``).

    python scripts/v2/paper/make_example_trace.py --csv data/raw/D1/14233429/NH025.csv
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from scripts.v2.eval_real_traces import _read_d1_csv, clean_and_regularize_series  # noqa: E402
from src.museum_v2.objects import compute_object_response, load_object_specs  # noqa: E402

LAYERS = (("wooden_sculpture", "surface"), ("panel_painting", "surface"), ("panel_painting", "bulk"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", type=Path, required=True)
    ap.add_argument("--start", default="2022-04-11")
    ap.add_argument("--days", type=int, default=42)
    ap.add_argument("--out", type=Path, default=ROOT / "results_summary/S5.3/fig3_example_trace.json")
    a = ap.parse_args()
    ep, tc, rh = _read_d1_csv([a.csv])
    segs, _ = clean_and_regularize_series(ep, tc, rh, dt_hours=0.25)
    specs = load_object_specs()
    start = datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc).timestamp()
    seg = next(s for s in segs if s.start_epoch_s <= start and start + a.days * 86400 <= s.end_epoch_s)
    i0 = int(round((start - seg.start_epoch_s) / 900.0))
    i1 = i0 + a.days * 96
    out = {
        "source": {"dataset": "Zenodo 14233429 (CC BY 4.0)", "file": a.csv.name, "sha256": hashlib.sha256(a.csv.read_bytes()).hexdigest()},
        "note": "Air RH is measured. Object values are calculated, in % RH equivalent, from the start of the record.",
        "start": a.start, "days": a.days, "dt_hours": 1.0, "air_rh": [], "objects": {},
    }
    out["air_rh"] = np.round(seg.rh_percent[i0:i1:4], 2).tolist()
    for obj, layer in LAYERS:
        r = compute_object_response(seg.rh_percent, specs[obj], dt_hours=seg.dt_hours)
        y = r.surface if layer == "surface" else r.bulk
        out["objects"][f"{obj}|{layer}"] = np.round(np.asarray(y)[i0:i1:4], 2).tolist()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out) + "\n", encoding="utf-8")
    print("written", a.out.relative_to(ROOT), len(out["air_rh"]), "hours")


if __name__ == "__main__":
    main()
