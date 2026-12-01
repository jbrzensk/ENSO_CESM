import csv
import logging
import math
import pathlib
import subprocess
import sys
import textwrap

import pytest

import extract_nino34_plot_data as extract
from build_climatology import build_climatology
from check_warming import compute_nino34_sst, compute_seasonal_nino34_sst
from enso_mcb_state import CycleState, Stage, save_state
from test_build_climatology import sst_filename, write_sst_file
from test_check_warming import make_pop_monthly_history_file

SCRIPT = str(pathlib.Path(__file__).resolve().parent.parent / "extract_nino34_plot_data.py")

MEMBER = "LE2-1091.005"
PREFIX = "b.e21.BSSP370smbb.f09_g17.ENSO_JJASONDJF_375cm3"
ROOT = f"{PREFIX}.1091.r.branch.000"
BRANCH_1 = f"{PREFIX}.1091.branch.001"
BRANCH_2 = f"{PREFIX}.1091.branch.002"


def make_case(caseroot, case_name, run_type, refcase, startdate, seeding_amt=None):
    case_dir = pathlib.Path(caseroot) / case_name
    case_dir.mkdir(parents=True)
    (case_dir / "env_run.xml").write_text(textwrap.dedent(f"""\
        <?xml version="1.0"?>
        <file id="env_run.xml" version="2.0">
          <group id="run_begin_stop_restart">
            <entry id="RUN_TYPE" value="{run_type}">
              <type>char</type>
            </entry>
            <entry id="RUN_STARTDATE" value="{startdate}">
              <type>char</type>
            </entry>
            <entry id="RUN_REFCASE" value="{refcase}">
              <type>char</type>
            </entry>
          </group>
        </file>
    """))
    if seeding_amt is not None:
        (case_dir / "user_nl_cam").write_text(f"MCB_seeding_amt = {seeding_amt}\n")
    return case_dir


def hist_path(scratchroot, case_name, year, month):
    hist_dir = pathlib.Path(scratchroot) / "archive" / case_name / "ocn" / "hist"
    hist_dir.mkdir(parents=True, exist_ok=True)
    return hist_dir / f"{case_name}.pop.h.{year:04d}-{month:02d}.nc"


def write_history_months(scratchroot, case_name, start, n_months, value_for_month):
    for k in range(n_months):
        year, month = extract.add_months(*start, k)
        make_pop_monthly_history_file(hist_path(scratchroot, case_name, year, month),
                                      value_for_month(year, month), 15.0)


def member_value(year, month):
    """A CESM2-LE Nino3.4 SST that differs every month."""
    return 26.0 + 0.02 * (year - 2000) + 0.1 * month + 0.3 * math.sin(year * 12 + month)


def write_member_tseries(sst_dir, start_year, n_years):
    sst_dir.mkdir(parents=True, exist_ok=True)
    write_sst_file(sst_dir / sst_filename("BSSP370smbb", MEMBER, start_year, n_years),
                   start_year, n_years, member_value)


def read_rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def lineage(tmp_path):
    """A two-case lineage: a hybrid start on 2030-01-01 that ran to
    2031-03-01, and an MCB branch of it from 2030-06-01 that has run to
    2031-06-01."""
    config = {
        "caseroot": str(tmp_path / "cases"),
        "scratchroot": str(tmp_path / "scratch"),
        "climatology_sst_dir": str(tmp_path / "sst"),
        "climatology_forcing_variant": "smbb",
    }
    make_case(config["caseroot"], ROOT, "hybrid", f"b.e21.BSSP370smbb.f09_g17.{MEMBER}",
              "2030-01-01", seeding_amt=0)
    make_case(config["caseroot"], BRANCH_1, "branch", ROOT, "2030-06-01", seeding_amt=0)
    write_history_months(config["scratchroot"], ROOT, (2030, 1), 14, lambda y, m: 27.0 + m / 10)
    write_history_months(config["scratchroot"], BRANCH_1, (2030, 6), 12, lambda y, m: 26.0 + m / 10)
    write_member_tseries(tmp_path / "sst", 2000, 31)
    state_file = tmp_path / "state" / "enso_mcb_1091r.json"
    save_state(str(state_file), CycleState(
        lineage_name="enso_mcb_1091r", case_name=BRANCH_1,
        stage=Stage.RUNNING, branch_number=1, year=2031,
    ))
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    return config, str(state_file), output_dir


def test_walk_lineage_follows_run_refcase_back_to_the_hybrid_start(tmp_path):
    caseroot = tmp_path / "cases"
    make_case(caseroot, ROOT, "hybrid", f"b.e21.BSSP370smbb.f09_g17.{MEMBER}", "2030-01-01")
    make_case(caseroot, BRANCH_1, "branch", ROOT, "2031-06-01")
    make_case(caseroot, BRANCH_2, "branch", BRANCH_1, "2034-06-01")
    # Same naming pattern, different lineage: must not be picked up.
    make_case(caseroot, f"{PREFIX}.1091.branch.000", "hybrid",
              f"b.e21.BSSP370smbb.f09_g17.{MEMBER}", "2030-01-01")

    cases = extract.walk_lineage(str(caseroot), BRANCH_2)

    assert [case["case_name"] for case in cases] == [ROOT, BRANCH_1, BRANCH_2]
    assert [case["start_date"] for case in cases] == ["2030-01-01", "2031-06-01", "2034-06-01"]
    assert extract.cesm2_le_member(cases[0]) == MEMBER


def test_walk_lineage_stops_at_a_branch_whose_parent_is_not_in_caseroot(tmp_path):
    caseroot = tmp_path / "cases"
    make_case(caseroot, BRANCH_1, "branch", "some.case.not.here", "2031-06-01")
    make_case(caseroot, BRANCH_2, "branch", BRANCH_1, "2034-06-01")

    cases = extract.walk_lineage(str(caseroot), BRANCH_2)

    assert [case["case_name"] for case in cases] == [BRANCH_1, BRANCH_2]


def test_walk_lineage_raises_for_a_missing_case_directory(tmp_path):
    with pytest.raises(FileNotFoundError, match="case directory not found"):
        extract.walk_lineage(str(tmp_path), BRANCH_1)


def test_cesm2_le_member_raises_when_the_first_case_is_not_from_cesm2_le():
    with pytest.raises(ValueError, match="not a CESM2-LE member"):
        extract.cesm2_le_member({"case_name": ROOT, "refcase": "some.other.case"})


def test_read_mcb_seeding_amt_takes_the_last_uncommented_setting(tmp_path):
    (tmp_path / "user_nl_cam").write_text(
        "MCB_seeding_amt = 1\n! MCB_seeding_amt = 5\nMCB_seeding_amt = 0\n")

    assert extract.read_mcb_seeding_amt(str(tmp_path)) == "0"


def test_mcb_months_run_june_through_february():
    months = extract.mcb_months("2031-06-01")

    assert months[0] == (2031, 6)
    assert months[-1] == (2032, 2)
    assert len(months) == 9


def test_history_files_ignores_the_daily_stream(tmp_path):
    make_pop_monthly_history_file(hist_path(tmp_path, ROOT, 2030, 6), 27.0, 15.0)
    daily = hist_path(tmp_path, ROOT, 2030, 6).with_name(f"{ROOT}.pop.h.nday1.2030-06-01.nc")
    daily.write_text("not a monthly file")

    files = extract.history_files(str(tmp_path), ROOT)

    assert list(files) == [(2030, 6)]


def test_case_nino34_skips_an_unreadable_file(tmp_path, caplog):
    good = hist_path(tmp_path, ROOT, 2030, 6)
    make_pop_monthly_history_file(good, 27.5, 15.0)
    bad = hist_path(tmp_path, ROOT, 2030, 7)
    bad.write_text("truncated")

    with caplog.at_level(logging.WARNING):
        values, n_read = extract.case_nino34({(2030, 6): str(good), (2030, 7): str(bad)}, {})

    assert values == {(2030, 6): pytest.approx(27.5)}
    assert n_read == 1
    assert "Skipping unreadable history file" in caplog.text


def test_member_nino34_reads_each_month_from_the_tseries(tmp_path):
    write_member_tseries(tmp_path, 2015, 10)

    values = extract.member_nino34(str(tmp_path), MEMBER, "smbb", 2016, 2018)

    assert len(values) == 36
    assert values[(2016, 1)] == pytest.approx(member_value(2016, 1))
    assert values[(2018, 12)] == pytest.approx(member_value(2018, 12))


def test_djf_mean_of_monthly_anomalies_matches_the_warming_check(tmp_path):
    sst_dir = tmp_path / "sst"
    write_member_tseries(sst_dir, 2000, 50)
    season = 2040
    djf = [(season, 12), (season + 1, 1), (season + 1, 2)]
    case_values = dict(zip(djf, (28.1, 28.6, 27.9)))
    history = []
    for year, month in djf:
        path = hist_path(tmp_path / "scratch", ROOT, year, month)
        make_pop_monthly_history_file(path, case_values[(year, month)], 15.0)
        history.append(str(path))
    climatology_file = tmp_path / "climatology.nc"
    build_climatology(str(sst_dir), MEMBER, "smbb", season, str(climatology_file))
    warming_check_anomaly = (compute_seasonal_nino34_sst(history, sst_var="TEMP")
                             - compute_nino34_sst(str(climatology_file)))

    reference = extract.member_nino34(str(sst_dir), MEMBER, "smbb", *extract.reference_window(djf))
    anomalies = [case_values[ym] - extract.monthly_climatology(reference, *ym) for ym in djf]

    assert sum(anomalies) / 3 == pytest.approx(warming_check_anomaly, abs=1e-9)


def test_monthly_climatology_raises_when_reference_years_are_missing():
    reference = {(y, 6): 27.0 for y in range(2001, 2030)}  # 2000 missing

    with pytest.raises(ValueError, match=r"years \[2000\]"):
        extract.monthly_climatology(reference, 2030, 6)


def test_extract_lineage_writes_cases_nino34_and_reference_csvs(lineage):
    config, state_file, output_dir = lineage

    extract.extract_lineage(state_file, config, str(output_dir))

    cases = read_rows(output_dir / "enso_mcb_1091r_cases.csv")
    assert [row["case_name"] for row in cases] == [ROOT, BRANCH_1]
    assert cases[0]["member"] == MEMBER
    assert cases[0]["parent_case"] == ""
    assert cases[0]["mcb_months"] == "0"
    assert (cases[0]["first_year"], cases[0]["first_month"]) == ("2030", "1")
    assert (cases[0]["last_year"], cases[0]["last_month"]) == ("2031", "2")
    assert cases[1]["parent_case"] == ROOT
    assert cases[1]["branch_number"] == "1"
    assert (cases[1]["mcb_start_year"], cases[1]["mcb_start_month"]) == ("2030", "6")
    assert cases[1]["mcb_months"] == "9"

    nino34 = read_rows(output_dir / "enso_mcb_1091r_nino34.csv")
    assert len(nino34) == 14 + 12
    branch_rows = [row for row in nino34 if row["case_name"] == BRANCH_1]
    seeded = [(row["year"], row["month"]) for row in branch_rows if row["mcb"] == "1"]
    assert seeded[0] == ("2030", "6") and seeded[-1] == ("2031", "2") and len(seeded) == 9
    assert all(row["mcb"] == "0" for row in nino34 if row["case_name"] == ROOT)
    june = next(row for row in branch_rows if (row["year"], row["month"]) == ("2030", "6"))
    expected_climatology = sum(member_value(y, 6) for y in range(2000, 2030)) / 30
    assert float(june["nino34_sst_c"]) == pytest.approx(26.6)
    assert float(june["climatology_c"]) == pytest.approx(expected_climatology, abs=1e-4)
    assert float(june["anomaly_c"]) == pytest.approx(26.6 - expected_climatology, abs=1e-4)

    reference = read_rows(output_dir / "enso_mcb_1091r_reference.csv")
    assert (reference[0]["year"], reference[0]["month"]) == ("2000", "1")
    assert (reference[-1]["year"], reference[-1]["month"]) == ("2030", "12")


def test_extract_lineage_rereads_only_new_history_files(lineage, monkeypatch):
    config, state_file, output_dir = lineage
    extract.extract_lineage(state_file, config, str(output_dir))
    write_history_months(config["scratchroot"], BRANCH_1, (2031, 6), 1, lambda y, m: 27.0)
    read_paths = []
    real_compute = extract.compute_nino34_sst
    monkeypatch.setattr(extract, "compute_nino34_sst",
                        lambda path, **kw: read_paths.append(path) or real_compute(path, **kw))

    extract.extract_lineage(state_file, config, str(output_dir))

    assert [pathlib.Path(p).name for p in read_paths] == [f"{BRANCH_1}.pop.h.2031-06.nc"]
    assert len(read_rows(output_dir / "enso_mcb_1091r_nino34.csv")) == 14 + 13


def test_extract_lineage_recompute_rereads_every_history_file(lineage, monkeypatch):
    config, state_file, output_dir = lineage
    extract.extract_lineage(state_file, config, str(output_dir))
    read_paths = []
    real_compute = extract.compute_nino34_sst
    monkeypatch.setattr(extract, "compute_nino34_sst",
                        lambda path, **kw: read_paths.append(path) or real_compute(path, **kw))

    extract.extract_lineage(state_file, config, str(output_dir), recompute=True)

    assert len(read_paths) == 14 + 12


def test_extract_lineage_raises_when_no_history_files_are_archived(lineage, tmp_path):
    config, state_file, output_dir = lineage
    config["scratchroot"] = str(tmp_path / "empty_scratch")

    with pytest.raises(ValueError, match="no archived monthly history files"):
        extract.extract_lineage(state_file, config, str(output_dir))


def test_warns_when_a_case_outside_its_mcb_period_still_seeds(caplog):
    cases = [
        {"case_name": ROOT, "mcb_seeding_amt_now": "1"},
        {"case_name": BRANCH_1, "mcb_seeding_amt_now": "0"},
        {"case_name": BRANCH_2, "mcb_seeding_amt_now": "1"},
    ]

    with caplog.at_level(logging.WARNING):
        extract.warn_unexpected_seeding(cases, Stage.MCB_ON)

    assert ROOT in caplog.text
    assert BRANCH_2 not in caplog.text


def test_cli_extracts_each_state_file(lineage, tmp_path):
    config, state_file, output_dir = lineage
    config_file = tmp_path / "config.yaml"
    config_file.write_text(textwrap.dedent(f"""\
        ens: "1091"
        resoln: "f09_g17"
        compset: "BSSP370smbb"
        project: "UCSD0083"
        srcdir: "/tmp/srcdir"
        tagdir: "/tmp/tagdir"
        caseroot: "{config['caseroot']}"
        scratchroot: "{config['scratchroot']}"
        climatology_sst_dir: "{config['climatology_sst_dir']}"
        climatology_cache_dir: "{tmp_path}/climatology_cache"
        climatology_forcing_variant: "smbb"
        climatology_member_ordinal: "005"
        build_climatology_script: "build_climatology.py"
        warming_threshold_c: 1.0
        end_year: 2060
        python_exe: "python3"
        check_warming_script: "check_warming.py"
        create_branch_case_script: "create_branch_case.sh"
        orchestrator_wrapper_script: "orchestrator_wrapper.sh"
        orchestrator_queue: "main"
    """))

    result = subprocess.run(
        [sys.executable, SCRIPT, "--state-file", state_file, str(tmp_path / "missing.json"),
         "--config-file", str(config_file), "--output-dir", str(output_dir)],
        capture_output=True, text=True,
    )

    assert result.returncode == 1  # the missing state file fails; the other still runs
    assert (output_dir / "enso_mcb_1091r_nino34.csv").exists()
    assert "missing.json" in result.stderr
