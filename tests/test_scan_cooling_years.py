import json
import pathlib
import subprocess
import sys

import pytest

import scan_warming_years
from scan_cooling_years import scan
from test_scan_warming_years import (MEMBER, VARIANT, flat_with_warm_season, results_by_year,
                                     write_member_file)

SCRIPT = str(pathlib.Path(__file__).resolve().parent.parent / "scan_cooling_years.py")


def test_scan_flags_a_cold_djf_season(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, flat_with_warm_season(2040, 25.5))

    results = results_by_year(
        scan(str(sst_dir), MEMBER, VARIANT, 2035, 2045, -1.0, str(tmp_path / "cache")))

    assert sorted(results) == list(range(2035, 2046))
    assert [y for y, r in results.items() if r["cooling"]] == [2040]
    assert results[2040]["anomaly_c"] == pytest.approx(-1.5)
    # Seasons after 2040 have the cold season in their 30-season baseline:
    # (29 * 27.0 + 25.5) / 30 = 26.95, so their anomaly is +0.05.
    for year in range(2035, 2040):
        assert results[year]["anomaly_c"] == pytest.approx(0.0)
    for year in range(2041, 2046):
        assert results[year]["anomaly_c"] == pytest.approx(0.05)


def test_scan_does_not_flag_a_warm_season(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, flat_with_warm_season(2040, 28.5))

    results = scan(str(sst_dir), MEMBER, VARIANT, 2038, 2042, -1.0, str(tmp_path / "cache"))

    assert not any(r["cooling"] for r in results)


def test_scan_reports_the_same_anomalies_as_scan_warming_years(tmp_path):
    def value_for_month(year, month):
        return 26.0 + 0.05 * (year - 2000) + 0.2 * month + 0.3 * ((year * 7 + month * 5) % 11)

    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, value_for_month)
    cache_dir = str(tmp_path / "cache")

    cooling = scan(str(sst_dir), MEMBER, VARIANT, 2032, 2046, -1.0, cache_dir)
    warming = scan_warming_years.scan(str(sst_dir), MEMBER, VARIANT, 2032, 2046, 1.0, cache_dir)

    assert [(r["year"], r["anomaly_c"]) for r in cooling] == \
        [(r["year"], r["anomaly_c"]) for r in warming]


def test_scan_reports_a_season_with_missing_months(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, lambda year, month: 27.0)  # ends 204912

    [result] = scan(str(sst_dir), MEMBER, VARIANT, 2049, 2049, -1.0, str(tmp_path / "cache"))

    assert "cooling" not in result
    assert "2050-01" in result["error"]


def test_cli_flags_cooling_with_the_default_threshold(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, flat_with_warm_season(2040, 25.5))

    result = subprocess.run(
        [sys.executable, SCRIPT, "--sst-dir", str(sst_dir), "--member", MEMBER,
         "--start-year", "2039", "--end-year", "2040", "--cache-dir", str(tmp_path / "cache")],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "2039 (Dec 2039-Feb 2040): anomaly=+0.000C"
    assert lines[1] == "2040 (Dec 2040-Feb 2041): anomaly=-1.500C <-- COOLING"
    assert [r["cooling"] for r in json.loads(lines[2])] == [False, True]


def test_default_cache_is_shared_with_scan_warming_years():
    """Both tools build the same baselines, so one reuses what the other built."""
    import scan_cooling_years
    assert scan_cooling_years.DEFAULT_CACHE_DIR == scan_warming_years.DEFAULT_CACHE_DIR
