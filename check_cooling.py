#!/usr/bin/env python3
"""Computes the seasonal (DJF) Nino3.4 SST anomaly for a set of CESM monthly
ocean history files against a climatology reference file, and reports
whether it reaches the La Nina (cooling) threshold.

This is the La Nina counterpart of check_warming.py. The Nino3.4 box, the
equally weighted DJF mean and the anomaly come from check_warming.py's own
functions, so both scripts measure the same anomaly. A season is cooling
when its anomaly is at or below the threshold (default -1.0 C).

Nothing in the automated cycle calls this script."""
import argparse
import json
import sys

from check_warming import compute_anomaly, compute_nino34_sst, compute_seasonal_nino34_sst


def is_cooling(anomaly_c: float, threshold_c: float) -> bool:
    return anomaly_c <= threshold_c


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history-files", nargs="+", required=True,
                        help="monthly POP history files to average (the DJF season: "
                             "Dec, Jan, Feb)")
    parser.add_argument("--climatology-file", required=True)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--threshold", type=float, default=-1.0,
                        help="cooling when the anomaly is at or below this, in C (default: -1.0)")
    # As in check_warming.py: a CESM2 POP monthly history file has only 3-D
    # TEMP (top level used), while build_climatology.py's output has 2-D SST.
    parser.add_argument("--history-sst-var", default="TEMP",
                        help="history-file temperature variable (default: TEMP, top level used)")
    parser.add_argument("--climatology-sst-var", default="SST",
                        help="climatology-file SST variable (default: SST)")
    parser.add_argument("--area-var", default="TAREA", help="cell-area variable name (default: TAREA)")
    parser.add_argument("--lat-var", default="TLAT", help="latitude variable name (default: TLAT)")
    parser.add_argument("--lon-var", default="TLONG", help="longitude variable name (default: TLONG)")
    args = parser.parse_args()

    grid_names = dict(area_var=args.area_var, lat_var=args.lat_var, lon_var=args.lon_var)

    try:
        sst_value = compute_seasonal_nino34_sst(
            args.history_files, sst_var=args.history_sst_var, **grid_names)
        climatology_value = compute_nino34_sst(
            args.climatology_file, sst_var=args.climatology_sst_var, **grid_names)
        anomaly_c = compute_anomaly(sst_value, climatology_value)
        cooling = is_cooling(anomaly_c, args.threshold)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)

    print(json.dumps({"year": args.year, "anomaly_c": round(anomaly_c, 3), "cooling": cooling}))


if __name__ == "__main__":
    main()
