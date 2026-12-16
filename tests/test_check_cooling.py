import json
import pathlib
import subprocess
import sys

import pytest

from check_cooling import is_cooling
from test_check_warming import make_pop_monthly_history_file, make_synthetic_history_file

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = str(REPO / "check_cooling.py")
WARMING_SCRIPT = str(REPO / "check_warming.py")


def make_djf_files(tmp_path, values):
    files = []
    for name, value in zip(("dec.nc", "jan.nc", "feb.nc"), values):
        make_pop_monthly_history_file(tmp_path / name, sst_value_inside_box=value,
                                      sst_value_outside_box=15.0)
        files.append(str(tmp_path / name))
    return files


def make_climatology(tmp_path, value=27.5):
    path = tmp_path / "clim.nc"
    make_synthetic_history_file(path, sst_value_inside_box=value, sst_value_outside_box=15.0)
    return str(path)


def run(script, *args):
    return subprocess.run([sys.executable, script, *args], capture_output=True, text=True)


def test_is_cooling_true_at_or_below_threshold():
    assert is_cooling(anomaly_c=-1.0, threshold_c=-1.0) is True
    assert is_cooling(anomaly_c=-1.5, threshold_c=-1.0) is True


def test_is_cooling_false_above_threshold():
    assert is_cooling(anomaly_c=-0.9, threshold_c=-1.0) is False
    assert is_cooling(anomaly_c=1.5, threshold_c=-1.0) is False


def test_cli_flags_a_cold_djf_season_with_the_default_threshold(tmp_path):
    """Dec/Jan/Feb Nino3.4 of 25.5/26.0/26.5 -> DJF mean 26.0; against a 27.5
    climatology that is a -1.5 C anomaly, at or below the default -1.0."""
    files = make_djf_files(tmp_path, (25.5, 26.0, 26.5))

    result = run(SCRIPT, "--history-files", *files,
                 "--climatology-file", make_climatology(tmp_path), "--year", "2054")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"year": 2054, "anomaly_c": pytest.approx(-1.5, abs=0.01),
                                         "cooling": True}


def test_cli_does_not_flag_a_mildly_cool_or_warm_season(tmp_path):
    for values, expected_anomaly in (((27.0, 27.0, 27.0), -0.5), ((29.0, 29.0, 29.0), 1.5)):
        files = make_djf_files(tmp_path, values)

        result = run(SCRIPT, "--history-files", *files,
                     "--climatology-file", make_climatology(tmp_path), "--year", "2054")

        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)
        assert payload["anomaly_c"] == pytest.approx(expected_anomaly, abs=0.01)
        assert payload["cooling"] is False


def test_cli_reports_the_same_anomaly_as_check_warming(tmp_path):
    files = make_djf_files(tmp_path, (25.9, 26.3, 26.8))
    climatology = make_climatology(tmp_path)
    args = ("--history-files", *files, "--climatology-file", climatology, "--year", "2054")

    cooling = json.loads(run(SCRIPT, *args).stdout)
    warming = json.loads(run(WARMING_SCRIPT, *args).stdout)

    assert cooling["anomaly_c"] == warming["anomaly_c"]


def test_cli_fails_clearly_on_missing_history_file(tmp_path):
    result = run(SCRIPT, "--history-files", str(tmp_path / "does_not_exist.nc"),
                 "--climatology-file", make_climatology(tmp_path), "--year", "2054")

    assert result.returncode == 1
    assert "error" in json.loads(result.stderr)


@pytest.mark.parametrize("event_name, djf_values, script", [
    ("el_nino", (28.5, 28.7, 28.9), WARMING_SCRIPT),   # anomaly +1.2 C
    ("la_nina", (26.1, 26.3, 26.5), SCRIPT),           # anomaly -1.2 C
])
def test_the_cycle_reads_each_events_verdict_from_its_real_check_script(
        tmp_path, event_name, djf_values, script):
    """The orchestrator looks up the verdict under the event's result key;
    it must be the key the real script prints."""
    import enso_mcb_jobs as jobs
    from enso_mcb_config import EVENTS
    from enso_mcb_orchestrator import event_detected

    event = EVENTS[event_name]
    threshold = 1.0 if event_name == "el_nino" else -1.0
    result = jobs.run_event_check(sys.executable, script, make_djf_files(tmp_path, djf_values),
                                  make_climatology(tmp_path), 2054, threshold)

    assert result["anomaly_c"] == pytest.approx(1.2 if event_name == "el_nino" else -1.2)
    assert event_detected(result, event.result_key, script) is True
