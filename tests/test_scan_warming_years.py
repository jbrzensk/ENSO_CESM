import pytest

from build_climatology import build_climatology
from check_warming import compute_nino34_sst, compute_seasonal_nino34_sst
from scan_warming_years import scan
from test_build_climatology import djf_season_of, sst_filename, write_sst_file
from test_check_warming import make_pop_monthly_history_file, make_synthetic_history_file

MEMBER = "LE2-1091.005"
VARIANT = "smbb"
CASE_PREFIX = "BSSP370smbb"


def write_member_file(sst_dir, start_year, n_years, value_for_month):
    path = sst_dir / sst_filename(CASE_PREFIX, MEMBER, start_year, n_years)
    write_sst_file(path, start_year, n_years, value_for_month)
    return path


def flat_with_warm_season(warm_season, warm_value, base_value=27.0, june_value=None):
    """Every month at base_value, except DJF season `warm_season` at warm_value
    and (if given) every June at june_value."""
    def value_for_month(year, month):
        if djf_season_of(year, month) == warm_season:
            return warm_value
        if june_value is not None and month == 6:
            return june_value
        return base_value
    return value_for_month


def results_by_year(results):
    return {r["year"]: r for r in results}


def test_scan_flags_a_warm_djf_season_not_a_warm_june(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50,
                      flat_with_warm_season(2040, 28.5, june_value=29.0))

    results = results_by_year(
        scan(str(sst_dir), MEMBER, VARIANT, 2035, 2045, 1.0, str(tmp_path / "cache")))

    assert sorted(results) == list(range(2035, 2046))
    assert [y for y, r in results.items() if r["warming"]] == [2040]
    assert results[2040]["anomaly_c"] == pytest.approx(1.5)
    # Seasons before 2040 sit on a flat 27.0 baseline. Seasons after it have
    # the warm 2040 season in their 30-season baseline: (29 * 27.0 + 28.5) / 30.
    for year in range(2035, 2040):
        assert results[year]["anomaly_c"] == pytest.approx(0.0)
    for year in range(2041, 2046):
        assert results[year]["anomaly_c"] == pytest.approx(-0.05)


def test_scan_anomaly_matches_check_warming(tmp_path):
    def value_for_month(year, month):
        return 26.0 + 0.05 * (year - 2000) + 0.2 * month + 0.03 * ((year * 7 + month * 5) % 11)

    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, value_for_month)

    history_files = []
    for year, month in [(2040, 12), (2041, 1), (2041, 2)]:
        path = tmp_path / f"case.pop.h.{year:04d}-{month:02d}.nc"
        make_pop_monthly_history_file(path, value_for_month(year, month), 15.0)
        history_files.append(str(path))
    climatology_path = tmp_path / "reference_climatology.nc"
    build_climatology(str(sst_dir), MEMBER, VARIANT, 2040, str(climatology_path))
    expected = (compute_seasonal_nino34_sst(history_files, sst_var="TEMP")
                - compute_nino34_sst(str(climatology_path)))

    [result] = scan(str(sst_dir), MEMBER, VARIANT, 2040, 2040, 1.0, str(tmp_path / "cache"))

    assert result["anomaly_c"] == pytest.approx(expected, abs=1e-3)


def test_scan_combines_a_season_split_across_files(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    values = flat_with_warm_season(2024, 28.2)
    write_member_file(sst_dir, 1990, 35, values)  # 199001-202412
    write_member_file(sst_dir, 2025, 25, values)  # 202501-204912

    [result] = scan(str(sst_dir), MEMBER, VARIANT, 2024, 2024, 1.0, str(tmp_path / "cache"))

    assert "error" not in result
    assert result["anomaly_c"] == pytest.approx(1.2)
    assert result["warming"] is True


def test_scan_reports_a_season_with_missing_months(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, lambda year, month: 27.0)  # ends 204912

    [result] = scan(str(sst_dir), MEMBER, VARIANT, 2049, 2049, 1.0, str(tmp_path / "cache"))

    assert "anomaly_c" not in result
    assert "2050-01" in result["error"]


def test_scan_ignores_climatology_cached_by_the_june_version(tmp_path):
    sst_dir = tmp_path / "sst"
    sst_dir.mkdir()
    write_member_file(sst_dir, 2000, 50, flat_with_warm_season(2040, 28.5))
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    make_synthetic_history_file(cache_dir / f"climatology_{VARIANT}_{MEMBER}_2040.nc", 0.0, 0.0)

    [result] = scan(str(sst_dir), MEMBER, VARIANT, 2040, 2040, 1.0, str(cache_dir))

    assert result["anomaly_c"] == pytest.approx(1.5)
