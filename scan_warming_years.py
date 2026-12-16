#!/usr/bin/env python3
"""Scan a CESM2-LE member's SST archive for DJF Niño3.4 warming seasons.

It applies exactly the warming check's definition of an El Niño season, by
reusing ``build_climatology.py`` and ``check_warming.py``:

- DJF season Y is December of year Y plus January and February of year Y+1,
  each month weighted equally;
- its Niño3.4 anomaly is taken against the mean of the BASELINE_YEARS (30)
  DJF seasons before it, from the same member's SST archive;
- the season is warming when the anomaly is at or above the threshold.

It is a hand-run preview, used to look at a member's internal ENSO cycle
before choosing a ``--start-year`` or a hybrid-case restart date. Nothing in
the automated cycle calls it.

Inputs
------
sst_dir : str
    Directory containing the CESM2-LE SST archive.
member : str
    CESM2-LE ensemble member identifier.
variant : str
    Forcing variant, such as ``"smbb"``.
start_year, end_year : int
    Inclusive range of DJF season years to scan.
threshold : float
    Nino3.4 anomaly threshold in degrees Celsius.
cache_dir : str
    Directory used to cache climatology files.

Outputs
-------
list of dict
    Results containing each season year and its anomaly, warming flag, or error.

Author
------
Jared Brzenski, Sept 2026

Example
-------
Command line usage::

    python scan_warming_years.py --sst-dir /path/to/sst \\
        --member LE2-1091.005 --start-year 2030 --end-year 2058 \\
        --threshold 1.0
"""
import argparse
import json
import os
import tempfile

import numpy as np
import xarray as xr

# Use existing build_climatology scripts
from build_climatology import (build_climatology, find_sst_files, nominal_year_month,
                               season_months)
from check_warming import compute_anomaly, compute_nino34_sst, is_warming

# Baselines are cached here across runs. scan_cooling_years.py uses the same
# directory, so either tool reuses the baselines the other built.
DEFAULT_CACHE_DIR = os.path.join(tempfile.gettempdir(), "scan_warming_years_cache")


def extract_djf_file(sst_dir: str, member: str, variant: str, season_year: int,
                     output_path: str) -> None:
    """Write DJF season `season_year`'s SST field (the equally weighted mean of
    December season_year, January and February season_year+1) to output_path,
    in the same SST/TAREA/TLAT/TLONG shape build_climatology.py's output uses,
    so check_warming.compute_nino34_sst() can be reused unchanged.

    The three months may sit in different tseries files. Raises ValueError if
    any of them is missing, or if a month appears twice."""
    wanted = season_months(season_year)
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    sst_by_month = {}
    area = lat = lon = None
    for path in find_sst_files(sst_dir, member, variant, season_year, season_year + 1):
        with xr.open_dataset(path, decode_times=time_coder) as ds:
            sst = ds["SST"]
            if "z_t" in sst.dims:
                sst = sst.isel(z_t=0)
            for i in range(ds.sizes["time"]):
                year_month = nominal_year_month(ds, i)
                if year_month not in wanted:
                    continue
                if year_month in sst_by_month:
                    raise ValueError(
                        f"duplicate SST value for {year_month[0]:04d}-{year_month[1]:02d} "
                        f"across SST files for member {member} — overlapping tseries "
                        f"files in {sst_dir}?"
                    )
                sst_by_month[year_month] = sst.isel(time=i).values.copy()
            if area is None:
                area = ds["TAREA"].values.copy()
                lat = ds["TLAT"].values.copy()
                lon = ds["TLONG"].values.copy()

    missing = [f"{y:04d}-{m:02d}" for y, m in wanted if (y, m) not in sst_by_month]
    if missing:
        raise ValueError(
            f"missing SST data for months {missing} of DJF season {season_year} "
            f"(member {member}, variant {variant}) in {sst_dir}"
        )

    out = xr.Dataset(
        {
            "SST": (("nlat", "nlon"), np.mean([sst_by_month[ym] for ym in wanted], axis=0)),
            "TAREA": (("nlat", "nlon"), area),
        },
        coords={
            "TLAT": (("nlat", "nlon"), lat),
            "TLONG": (("nlat", "nlon"), lon),
        },
    )
    out.to_netcdf(output_path)


def season_anomalies(sst_dir: str, member: str, variant: str, start_year: int,
                     end_year: int, cache_dir: str) -> list:
    """One dict per DJF season from start_year to end_year: {"year", "anomaly_c"}
    with the anomaly unrounded, or {"year", "error"} if the season cannot be
    computed. Shared with scan_cooling_years.py."""
    os.makedirs(cache_dir, exist_ok=True)
    results = []
    for year in range(start_year, end_year + 1):
        # The season is in the name (as in the orchestrator's cache), so a
        # climatology cached by the earlier June version is never reused.
        climatology_path = os.path.join(
            cache_dir, f"nino34_climatology_DJF_{variant}_{member}_{year}.nc")
        try:
            # Working files go in a directory private to this run. Another
            # scan sharing the cache may have a file open under a shared name,
            # and HDF5 will not create a file another handle has open (netCDF
            # reports that as PermissionError). A finished climatology is
            # moved into the cache in one atomic step.
            with tempfile.TemporaryDirectory(dir=cache_dir, prefix="scan_") as work_dir:
                if not os.path.exists(climatology_path):
                    built_path = os.path.join(work_dir, "climatology.nc")
                    build_climatology(sst_dir, member, variant, year, built_path)
                    os.replace(built_path, climatology_path)
                actual_path = os.path.join(work_dir, "actual_DJF.nc")
                extract_djf_file(sst_dir, member, variant, year, actual_path)
                sst_value = compute_nino34_sst(actual_path)
            climatology_value = compute_nino34_sst(climatology_path)
            results.append({"year": year,
                            "anomaly_c": compute_anomaly(sst_value, climatology_value)})
        except (ValueError, OSError) as exc:
            # One season that cannot be read is reported, and the scan goes on.
            results.append({"year": year, "error": str(exc)})
    return results


def scan(sst_dir: str, member: str, variant: str, start_year: int, end_year: int,
         threshold: float, cache_dir: str) -> list:
    results = []
    for season in season_anomalies(sst_dir, member, variant, start_year, end_year, cache_dir):
        if "error" in season:
            results.append(season)
            continue
        results.append({
            "year": season["year"],
            "anomaly_c": round(season["anomaly_c"], 3),
            "warming": is_warming(season["anomaly_c"], threshold),
        })
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sst-dir", required=True)
    parser.add_argument("--member", required=True, help='e.g. "LE2-1091.005"')
    parser.add_argument("--forcing-variant", default="smbb")
    parser.add_argument("--start-year", type=int, required=True,
                         help="first DJF season year to check (needs the BASELINE_YEARS seasons before it)")
    parser.add_argument("--end-year", type=int, required=True,
                         help="last DJF season year to check")
    parser.add_argument("--threshold", type=float, default=1.0)
    parser.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR,
                         help="climatology files are cached here across years/runs (default: a temp dir)")
    args = parser.parse_args()

    results = scan(args.sst_dir, args.member, args.forcing_variant,
                    args.start_year, args.end_year, args.threshold, args.cache_dir)

    for r in results:
        if "error" in r:
            print(f"{r['year']}: ERROR — {r['error']}")
        else:
            flag = " <-- WARMING" if r["warming"] else ""
            print(f"{r['year']} (Dec {r['year']}-Feb {r['year'] + 1}): "
                  f"anomaly={r['anomaly_c']:+.3f}C{flag}")

    print(json.dumps(results))


if __name__ == "__main__":
    main()
