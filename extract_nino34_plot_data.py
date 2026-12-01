#!/usr/bin/env python3
"""Extracts, on Derecho, the monthly Nino3.4 data for plotting every case of
an ENSO-MCB lineage on one panel (as in plots/Example_plot_ENSO.jpeg), into
small CSV files to copy to a local machine and plot with
plots/plot_nino34_branches.m.

A lineage is found from its state file. The case the state file names is the
lineage's newest case, and each case's env_run.xml names the case it branched
from (RUN_REFCASE), back to the lineage's first case: a hybrid start from a
CESM2-LE member, whose name gives the member the climatology is built from.
Every case after the first is an MCB branch, seeded for its first MCB_MONTHS
months (June Y through February Y+1).

For each lineage, three files are written to --output-dir:

  <lineage>_cases.csv      one row per case, oldest first: parent, start, MCB period
  <lineage>_nino34.csv     one row per case-month: Nino3.4 SST, climatology,
                           anomaly, MCB flag
  <lineage>_reference.csv  the CESM2-LE member's monthly Nino3.4 SST that the
                           climatology is built from

The anomaly for month M of year Y is the case's Nino3.4 SST minus the
CESM2-LE member's mean month-M Nino3.4 SST over years Y-30 to Y-1. That is
the rolling baseline build_climatology.py uses, so the December-February
mean of these monthly anomalies is check_warming.py's DJF anomaly for that
season.

A re-run reuses the case Nino3.4 values already in --output-dir and reads
only the history files of months not extracted yet; --recompute reads every
file again.
"""
import argparse
import csv
import glob
import logging
import os
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
import xarray as xr

from build_climatology import BASELINE_YEARS, find_sst_files, nominal_year_month
from check_warming import NINO34_LAT_BOUNDS, NINO34_LON_BOUNDS, compute_nino34_sst
from enso_mcb_config import load_config
from enso_mcb_decision import MCB_MONTHS
from enso_mcb_state import Stage, load_state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("extract_nino34_plot_data")

# POP's monthly-mean stream, <case>.pop.h.YYYY-MM.nc. The daily stream
# (<case>.pop.h.nday1.YYYY-MM-DD.nc) never matches.
HISTORY_FILE_RE = re.compile(r"\.pop\.h\.(\d{4})-(\d{2})\.nc$")
# A monthly history file has no 2-D SST, only 3-D TEMP, whose top level is
# the surface value; check_warming.py reads the same variable.
HISTORY_SST_VAR = "TEMP"
CESM2_LE_MEMBER_RE = re.compile(r"LE2-\d+\.\d+")
BRANCH_NUMBER_RE = re.compile(r"\.branch\.(\d+)$")
# The last uncommented assignment in user_nl_cam is the one in effect.
MCB_SEEDING_RE = re.compile(r"^\s*MCB_seeding_amt\s*=\s*([^\s!]+)", re.MULTILINE)

CASES_FIELDS = [
    "lineage", "member", "case_name", "branch_number", "parent_case", "run_type",
    "start_date", "first_year", "first_month", "last_year", "last_month",
    "mcb_start_year", "mcb_start_month", "mcb_months", "mcb_seeding_amt_now",
]
NINO34_FIELDS = [
    "case_name", "year", "month", "nino34_sst_c", "climatology_c", "anomaly_c", "mcb",
]
REFERENCE_FIELDS = ["member", "year", "month", "nino34_sst_c"]


def read_case_settings(case_dir: str) -> dict:
    """Every <entry id=... value=...> setting in a case's env_run.xml."""
    root = ET.parse(os.path.join(case_dir, "env_run.xml")).getroot()
    return {entry.get("id"): entry.get("value") for entry in root.iter("entry")}


def read_mcb_seeding_amt(case_dir: str):
    """The MCB_seeding_amt the case's user_nl_cam sets now, or None if unset."""
    path = os.path.join(case_dir, "user_nl_cam")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        values = MCB_SEEDING_RE.findall(f.read())
    return values[-1] if values else None


def walk_lineage(caseroot: str, newest_case: str) -> list:
    """The lineage's cases, oldest first.

    Follows RUN_REFCASE back from `newest_case`. The walk ends at the first
    case that is not a branch of another case in `caseroot`: the lineage's
    hybrid start from a CESM2-LE member.
    """
    cases = []
    case_name = newest_case
    while True:
        case_dir = os.path.join(caseroot, case_name)
        if not os.path.isdir(case_dir):
            raise FileNotFoundError(f"case directory not found: {case_dir}")
        settings = read_case_settings(case_dir)
        missing = [key for key in ("RUN_TYPE", "RUN_REFCASE", "RUN_STARTDATE")
                   if not settings.get(key)]
        if missing:
            raise ValueError(f"{case_dir}/env_run.xml has no value for {missing}")
        cases.append({
            "case_name": case_name,
            "run_type": settings["RUN_TYPE"],
            "refcase": settings["RUN_REFCASE"],
            "start_date": settings["RUN_STARTDATE"],
            "mcb_seeding_amt_now": read_mcb_seeding_amt(case_dir),
        })
        parent = settings["RUN_REFCASE"]
        if settings["RUN_TYPE"] != "branch" or not os.path.isdir(os.path.join(caseroot, parent)):
            break
        if any(case["case_name"] == parent for case in cases):
            raise ValueError(f"RUN_REFCASE chain from {newest_case} loops back to {parent}")
        case_name = parent
    cases.reverse()
    return cases


def cesm2_le_member(first_case: dict) -> str:
    """The CESM2-LE member (e.g. LE2-1091.005) the lineage was started from."""
    match = CESM2_LE_MEMBER_RE.search(first_case["refcase"])
    if not match:
        raise ValueError(
            f"the lineage's first case {first_case['case_name']} starts from "
            f"{first_case['refcase']!r}, not a CESM2-LE member, so there is no "
            "member to build the climatology from"
        )
    return match.group(0)


def add_months(year: int, month: int, n: int) -> tuple:
    index = year * 12 + (month - 1) + n
    return index // 12, index % 12 + 1


def mcb_months(start_date: str) -> list:
    """The (year, month)s an MCB branch starting on `start_date` is seeded for."""
    year, month = int(start_date[:4]), int(start_date[5:7])
    return [add_months(year, month, k) for k in range(MCB_MONTHS)]


def history_files(scratchroot: str, case_name: str) -> dict:
    """A case's archived monthly POP history files, keyed by (year, month)."""
    hist_dir = os.path.join(scratchroot, "archive", case_name, "ocn", "hist")
    files = {}
    for path in glob.glob(os.path.join(hist_dir, f"{case_name}.pop.h.*.nc")):
        match = HISTORY_FILE_RE.search(path)
        if match:
            files[(int(match.group(1)), int(match.group(2)))] = path
    return files


def case_nino34(files: dict, cached: dict) -> tuple:
    """Nino3.4 SST for each history file, reusing `cached` values.

    Returns the values keyed by (year, month) and how many files were read.
    A file that cannot be read is logged and left out, so it is read again
    on the next run rather than stopping the whole extraction.
    """
    values = {}
    n_read = 0
    for year_month, path in sorted(files.items()):
        if year_month in cached:
            values[year_month] = cached[year_month]
            continue
        try:
            values[year_month] = compute_nino34_sst(path, sst_var=HISTORY_SST_VAR)
        except (OSError, ValueError, KeyError) as exc:
            log.warning("Skipping unreadable history file %s: %s", path, exc)
            continue
        n_read += 1
    return values, n_read


def nino34_box_means(ds: xr.Dataset, sst_var: str = "SST", area_var: str = "TAREA",
                     lat_var: str = "TLAT", lon_var: str = "TLONG") -> np.ndarray:
    """The area-weighted Nino3.4 mean of every time step of `sst_var`,
    computed the way check_warming.compute_nino34_sst computes one."""
    lat = ds[lat_var]
    lon = ds[lon_var] % 360
    mask = (
        (lat >= NINO34_LAT_BOUNDS[0]) & (lat <= NINO34_LAT_BOUNDS[1]) &
        (lon >= NINO34_LON_BOUNDS[0]) & (lon <= NINO34_LON_BOUNDS[1])
    )
    sst = ds[sst_var]
    if "z_t" in sst.dims:
        sst = sst.isel(z_t=0)
    area = ds[area_var].where(mask)
    total_area = area.sum().values
    if total_area == 0:
        raise ValueError("Nino3.4 region mask matched no grid cells — check lat/lon "
                         "variable names and box bounds")
    return ((sst.where(mask) * area).sum(dim=lat.dims) / total_area).values


def member_nino34(sst_dir: str, member: str, variant: str, start_year: int,
                  end_year: int) -> dict:
    """The CESM2-LE member's monthly Nino3.4 SST for years start_year to
    end_year, keyed by (year, month), from the archive's SST tseries files."""
    time_coder = xr.coders.CFDatetimeCoder(use_cftime=True)
    values = {}
    for path in find_sst_files(sst_dir, member, variant, start_year, end_year):
        with xr.open_dataset(path, decode_times=time_coder) as ds:
            box_means = nino34_box_means(ds)
            for i in range(ds.sizes["time"]):
                year_month = nominal_year_month(ds, i)
                if not start_year <= year_month[0] <= end_year:
                    continue
                if year_month in values:
                    raise ValueError(
                        f"duplicate SST value for {year_month[0]:04d}-{year_month[1]:02d} "
                        f"across SST files for member {member} — overlapping tseries "
                        f"files in {sst_dir}?"
                    )
                values[year_month] = float(box_means[i])
    return values


def monthly_climatology(reference: dict, year: int, month: int) -> float:
    """The mean month-`month` Nino3.4 SST over the BASELINE_YEARS years
    before `year`."""
    years = range(year - BASELINE_YEARS, year)
    missing = [y for y in years if (y, month) not in reference]
    if missing:
        raise ValueError(
            f"no CESM2-LE Nino3.4 SST for month {month:02d} of years {missing} "
            f"(needed for the {year:04d}-{month:02d} climatology)"
        )
    return sum(reference[(y, month)] for y in years) / BASELINE_YEARS


def reference_window(case_months) -> tuple:
    """The CESM2-LE years needed for the climatology of every case month."""
    years = [year for year, _ in case_months]
    return min(years) - BASELINE_YEARS, max(years) - 1


def read_cached_nino34(path: str) -> dict:
    """Case Nino3.4 SST from a previous run's <lineage>_nino34.csv, keyed by
    case name, then (year, month)."""
    cached = {}
    if not os.path.exists(path):
        return cached
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            year_month = (int(row["year"]), int(row["month"]))
            cached.setdefault(row["case_name"], {})[year_month] = float(row["nino34_sst_c"])
    return cached


def read_cached_reference(path: str, member: str) -> dict:
    """CESM2-LE Nino3.4 SST from a previous run's <lineage>_reference.csv."""
    reference = {}
    if not os.path.exists(path):
        return reference
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            if row["member"] == member:
                reference[(int(row["year"]), int(row["month"]))] = float(row["nino34_sst_c"])
    return reference


def write_csv(path: str, fieldnames: list, rows: list) -> None:
    # Written to a temp file and renamed into place, so an interrupted run
    # never leaves a truncated file for the next run to reuse.
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp_path, path)


def is_nonzero(value) -> bool:
    try:
        return float(value) != 0
    except (TypeError, ValueError):
        return False


def warn_unexpected_seeding(cases: list, newest_stage: str) -> None:
    """Warn about any case whose user_nl_cam still turns seeding on, outside
    the one place it should: the newest case while it runs its MCB period.
    The plot assumes seeding only in each branch's first MCB_MONTHS months."""
    for index, case in enumerate(cases):
        newest_in_mcb = index == len(cases) - 1 and newest_stage == Stage.MCB_ON
        if is_nonzero(case["mcb_seeding_amt_now"]) and not newest_in_mcb:
            log.warning(
                "%s: user_nl_cam sets MCB_seeding_amt = %s. The plot marks MCB only "
                "over each branch's first %d months; check whether this case was "
                "seeded outside that period.",
                case["case_name"], case["mcb_seeding_amt_now"], MCB_MONTHS,
            )


def extract_lineage(state_file: str, config: dict, output_dir: str,
                    recompute: bool = False) -> None:
    state = load_state(state_file)
    lineage = state.lineage_name
    cases = walk_lineage(config["caseroot"], state.case_name)
    member = cesm2_le_member(cases[0])
    warn_unexpected_seeding(cases, state.stage)
    log.info("%s: %d case(s), CESM2-LE member %s", lineage, len(cases), member)

    nino34_path = os.path.join(output_dir, f"{lineage}_nino34.csv")
    reference_path = os.path.join(output_dir, f"{lineage}_reference.csv")
    cached = {} if recompute else read_cached_nino34(nino34_path)

    values_by_case = {}
    for case in cases:
        name = case["case_name"]
        files = history_files(config["scratchroot"], name)
        values, n_read = case_nino34(files, cached.get(name, {}))
        values_by_case[name] = values
        log.info("%s: %d month(s), %d read, %d reused", name, len(values), n_read,
                 len(values) - n_read)

    all_months = [ym for values in values_by_case.values() for ym in values]
    if not all_months:
        raise ValueError(f"no archived monthly history files found for any case of {lineage}")

    first_year, last_year = reference_window(all_months)
    needed = {(y, m) for y in range(first_year, last_year + 1) for m in range(1, 13)}
    reference = {} if recompute else read_cached_reference(reference_path, member)
    if not needed <= reference.keys():
        log.info("%s: reading CESM2-LE %s Nino3.4 SST for %d-%d", lineage, member,
                 first_year, last_year)
        reference = member_nino34(config["climatology_sst_dir"], member,
                                  config["climatology_forcing_variant"], first_year, last_year)

    case_rows = []
    nino34_rows = []
    for index, case in enumerate(cases):
        name = case["case_name"]
        values = values_by_case[name]
        # Every case after the first is an MCB branch of the one before it.
        seeded = mcb_months(case["start_date"]) if index > 0 else []
        branch_match = BRANCH_NUMBER_RE.search(name)
        months = sorted(values)
        case_rows.append({
            "lineage": lineage,
            "member": member,
            "case_name": name,
            "branch_number": int(branch_match.group(1)) if branch_match else "",
            "parent_case": cases[index - 1]["case_name"] if index > 0 else "",
            "run_type": case["run_type"],
            "start_date": case["start_date"],
            "first_year": months[0][0] if months else "",
            "first_month": months[0][1] if months else "",
            "last_year": months[-1][0] if months else "",
            "last_month": months[-1][1] if months else "",
            "mcb_start_year": seeded[0][0] if seeded else "",
            "mcb_start_month": seeded[0][1] if seeded else "",
            "mcb_months": len(seeded),
            "mcb_seeding_amt_now": case["mcb_seeding_amt_now"] or "",
        })
        for year, month in months:
            sst = values[(year, month)]
            climatology = monthly_climatology(reference, year, month)
            nino34_rows.append({
                "case_name": name,
                "year": year,
                "month": month,
                "nino34_sst_c": f"{sst:.4f}",
                "climatology_c": f"{climatology:.4f}",
                "anomaly_c": f"{sst - climatology:.4f}",
                "mcb": int((year, month) in seeded),
            })

    reference_rows = [
        {"member": member, "year": y, "month": m, "nino34_sst_c": f"{reference[(y, m)]:.4f}"}
        for y, m in sorted(reference)
    ]

    write_csv(os.path.join(output_dir, f"{lineage}_cases.csv"), CASES_FIELDS, case_rows)
    write_csv(nino34_path, NINO34_FIELDS, nino34_rows)
    write_csv(reference_path, REFERENCE_FIELDS, reference_rows)
    log.info("%s: wrote %s_{cases,nino34,reference}.csv to %s", lineage, lineage, output_dir)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-file", nargs="+", required=True,
                        help="one state file per lineage (e.g. state/enso_mcb_1011.json)")
    parser.add_argument("--config-file", default="enso_mcb_config.yaml",
                        help="for caseroot, scratchroot, climatology_sst_dir and "
                             "climatology_forcing_variant (default: enso_mcb_config.yaml)")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--recompute", action="store_true",
                        help="read every history file again instead of reusing the "
                             "values already in --output-dir")
    args = parser.parse_args()

    config = load_config(args.config_file)
    os.makedirs(args.output_dir, exist_ok=True)

    failed = False
    for state_file in args.state_file:
        try:
            extract_lineage(state_file, config, args.output_dir, args.recompute)
        except Exception:
            log.exception("Could not extract the lineage in %s", state_file)
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
