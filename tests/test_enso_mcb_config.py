import pathlib
import textwrap

import pytest

from enso_mcb_config import load_config


# Keys every lineage needs, whichever event it watches for.
COMMON_CONFIG = textwrap.dedent("""\
    ens: "1051"
    resoln: "f09_g17"
    compset: "BSSP370smbb"
    project: "UCSD0083"
    tagdir: "/tmp/tagdir"
    caseroot: "/tmp/caseroot"
    scratchroot: "/tmp/scratchroot"
    climatology_sst_dir: "/tmp/sst_tseries"
    climatology_cache_dir: "/tmp/climatology_cache"
    climatology_forcing_variant: "smbb"
    climatology_member_ordinal: "003"
    build_climatology_script: "build_climatology.py"
    end_year: 2100
    python_exe: "python3"
    create_branch_case_script: "create_branch_case.sh"
    orchestrator_wrapper_script: "orchestrator_wrapper.sh"
    orchestrator_queue: "main"
""")

EL_NINO_KEYS = textwrap.dedent("""\
    warming_threshold_c: 1.0
    check_warming_script: "check_warming.py"
""")

LA_NINA_KEYS = textwrap.dedent("""\
    cooling_threshold_c: -1.0
    check_cooling_script: "check_cooling.py"
""")

# A config written before the `event` key existed: it must still load as El Nino.
VALID_CONFIG = COMMON_CONFIG + EL_NINO_KEYS


def write_config(tmp_path, text):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(text)
    return str(config_path)


def test_load_config_reads_all_required_keys(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(VALID_CONFIG)

    config = load_config(str(config_path))

    assert config["ens"] == "1051"
    assert config["warming_threshold_c"] == 1.0
    assert config["end_year"] == 2100
    assert config["orchestrator_queue"] == "main"


def test_shipped_config_file_has_every_required_key():
    repo_config = pathlib.Path(__file__).resolve().parent.parent / "enso_mcb_config.yaml"

    config = load_config(str(repo_config))

    assert config["orchestrator_queue"]


def test_load_config_raises_on_missing_keys(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text('ens: "1051"\n')

    with pytest.raises(ValueError, match="missing required keys"):
        load_config(str(config_path))


def test_load_config_raises_clear_error_on_empty_file(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("")

    with pytest.raises(ValueError, match="did not parse to a YAML mapping"):
        load_config(str(config_path))


def test_load_config_raises_clear_error_when_yaml_is_not_a_mapping(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("- just\n- a\n- list\n")

    with pytest.raises(ValueError, match="did not parse to a YAML mapping"):
        load_config(str(config_path))


def test_config_without_event_watches_for_el_nino(tmp_path):
    config = load_config(write_config(tmp_path, VALID_CONFIG))

    assert config["event"] == "el_nino"


def test_la_nina_config_loads_without_the_warming_keys(tmp_path):
    config = load_config(write_config(
        tmp_path, COMMON_CONFIG + 'event: "la_nina"\n' + LA_NINA_KEYS))

    assert config["event"] == "la_nina"
    assert config["cooling_threshold_c"] == -1.0


def test_la_nina_config_requires_the_cooling_keys(tmp_path):
    path = write_config(tmp_path, COMMON_CONFIG + 'event: "la_nina"\n' + EL_NINO_KEYS)

    with pytest.raises(ValueError, match="missing required keys") as exc_info:
        load_config(path)

    assert "cooling_threshold_c" in str(exc_info.value)
    assert "check_cooling_script" in str(exc_info.value)


def test_el_nino_config_requires_the_warming_keys(tmp_path):
    path = write_config(tmp_path, COMMON_CONFIG + 'event: "el_nino"\n' + LA_NINA_KEYS)

    with pytest.raises(ValueError, match="missing required keys") as exc_info:
        load_config(path)

    assert "warming_threshold_c" in str(exc_info.value)
    assert "check_warming_script" in str(exc_info.value)


def test_load_config_rejects_an_unknown_event(tmp_path):
    path = write_config(tmp_path, COMMON_CONFIG + 'event: "la_nino"\n' + LA_NINA_KEYS)

    with pytest.raises(ValueError, match="la_nino"):
        load_config(path)


def test_cooling_threshold_must_be_below_zero(tmp_path):
    """check_cooling.py flags a season at or below the threshold, so a
    threshold of +1.0 (meaning "1 degree of cooling") would flag almost
    every season and branch nearly every year."""
    path = write_config(tmp_path, COMMON_CONFIG + 'event: "la_nina"\n'
                        + LA_NINA_KEYS.replace("-1.0", "1.0"))

    with pytest.raises(ValueError, match="cooling_threshold_c"):
        load_config(path)


def test_warming_threshold_must_be_above_zero(tmp_path):
    path = write_config(tmp_path, COMMON_CONFIG + EL_NINO_KEYS.replace("1.0", "-1.0"))

    with pytest.raises(ValueError, match="warming_threshold_c"):
        load_config(path)
