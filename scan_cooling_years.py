#!/usr/bin/env python3
"""Scan a CESM2-LE member's SST archive for DJF Niño3.4 cooling (La Niña) seasons.

This is the La Niña counterpart of ``scan_warming_years.py``, and it computes
each season's anomaly with that tool's own code:

- DJF season Y is December of year Y plus January and February of year Y+1,
  each month weighted equally;
- its Niño3.4 anomaly is taken against the mean of the BASELINE_YEARS (30)
  DJF seasons before it, from the same member's SST archive;
- the season is cooling when the anomaly is at or below the threshold
  (default -1.0 C), as in ``check_cooling.py``.

Baselines are cached in the same directory ``scan_warming_years.py`` uses, so
either tool reuses what the other built. It is a hand-run preview; nothing in
the automated cycle calls it.

Example
-------
Command line usage::

    python scan_cooling_years.py --sst-dir /path/to/sst \\
        --member LE2-1091.005 --start-year 2030 --end-year 2058
"""
import argparse
import json

from check_cooling import is_cooling
from scan_warming_years import DEFAULT_CACHE_DIR, season_anomalies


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
            "cooling": is_cooling(season["anomaly_c"], threshold),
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
    parser.add_argument("--threshold", type=float, default=-1.0,
                        help="cooling when the anomaly is at or below this, in C (default: -1.0)")
    parser.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR,
                        help="climatology files are cached here across years/runs; shared "
                             "with scan_warming_years.py (default: a temp dir)")
    args = parser.parse_args()

    results = scan(args.sst_dir, args.member, args.forcing_variant,
                   args.start_year, args.end_year, args.threshold, args.cache_dir)

    for r in results:
        if "error" in r:
            print(f"{r['year']}: ERROR — {r['error']}")
        else:
            flag = " <-- COOLING" if r["cooling"] else ""
            print(f"{r['year']} (Dec {r['year']}-Feb {r['year'] + 1}): "
                  f"anomaly={r['anomaly_c']:+.3f}C{flag}")

    print(json.dumps(results))


if __name__ == "__main__":
    main()
