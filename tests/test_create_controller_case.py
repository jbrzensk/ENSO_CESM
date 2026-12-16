import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = str(REPO / "create_controller_case.sh")
RESTARTS = "/glade/campaign/cgd/cesm/CESM2-LE/restarts"


def write_config(tmp_path, event, ens, ordinal, srcdir=True):
    """A config for one lineage, with every path inside tmp_path."""
    event_keys = {
        "el_nino": 'warming_threshold_c: 1.0\ncheck_warming_script: "check_warming.py"\n',
        "la_nina": 'cooling_threshold_c: -1.0\ncheck_cooling_script: "check_cooling.py"\n',
    }[event]
    text = textwrap.dedent(f"""\
        event: "{event}"
        ens: "{ens}"
        climatology_member_ordinal: "{ordinal}"
        resoln: "f09_g17"
        compset: "BSSP370smbb"
        project: "UCSD0083"
        tagdir: "{tmp_path}/tag"
        caseroot: "{tmp_path}/cases"
        scratchroot: "{tmp_path}/scratch"
        climatology_sst_dir: "{tmp_path}/sst"
        climatology_cache_dir: "{tmp_path}/cache"
        climatology_forcing_variant: "smbb"
        build_climatology_script: "build_climatology.py"
        end_year: 2060
        python_exe: "python3"
        create_branch_case_script: "create_branch_case.sh"
        orchestrator_wrapper_script: "orchestrator_wrapper.sh"
        orchestrator_queue: "main"
    """) + event_keys
    if srcdir:
        mods = tmp_path / "MCB_mods"
        mods.mkdir(exist_ok=True)
        (mods / "mcb_seeding.F90").write_text("! MCB mods\n")
        text += f'srcdir: "{mods}"\n'
    path = tmp_path / "lineage.yaml"
    path.write_text(text)
    return str(path)


def run_script(*args, cwd=None):
    env = dict(os.environ, DRY_RUN="1", ENSO_PYTHON=sys.executable)
    return subprocess.run(["bash", SCRIPT, *args], env=env, cwd=cwd,
                          capture_output=True, text=True)


def test_la_nina_first_case_is_named_lnso_and_starts_from_its_member(tmp_path):
    result = run_script(write_config(tmp_path, "la_nina", "1051", "003"))

    assert result.returncode == 0, result.stderr
    casedir = f"{tmp_path}/cases/b.e21.BSSP370smbb.f09_g17.LNSO_JJASONDJF_375cm3.1051.branch.000"
    assert f"DRYRUN: ./create_newcase --case {casedir} " in result.stdout
    assert "RUN_REFCASE=b.e21.BSSP370smbb.f09_g17.LE2-1051.003" in result.stdout
    assert (f"DRYRUN: cp {RESTARTS}/b.e21.BSSP370smbb.f09_g17.LE2-1051.003/rest/"
            "2030-01-01-00000/*") in result.stdout


def test_el_nino_first_case_is_named_enso_and_starts_from_its_member(tmp_path):
    result = run_script(write_config(tmp_path, "el_nino", "1091", "005"))

    assert result.returncode == 0, result.stderr
    assert ("cases/b.e21.BSSP370smbb.f09_g17.ENSO_JJASONDJF_375cm3.1091.branch.000 "
            in result.stdout)
    assert "RUN_REFCASE=b.e21.BSSP370smbb.f09_g17.LE2-1091.005" in result.stdout


def test_first_case_is_created_with_seeding_off(tmp_path):
    """A lineage's first case is the unperturbed run, so it must start unseeded."""
    result = run_script(write_config(tmp_path, "la_nina", "1051", "003"))

    assert result.returncode == 0, result.stderr
    assert "MCB_seeding_amt = 0" in result.stdout
    assert "MCB_seeding_amt = 1" not in result.stdout


def test_first_case_uses_the_configured_paths(tmp_path):
    result = run_script(write_config(tmp_path, "la_nina", "1051", "003"))

    assert result.returncode == 0, result.stderr
    name = "b.e21.BSSP370smbb.f09_g17.LNSO_JJASONDJF_375cm3.1051.branch.000"
    assert f"DOUT_S_ROOT={tmp_path}/scratch/archive/{name}/" in result.stdout
    assert f"RUNDIR={tmp_path}/scratch/{name}/run/" in result.stdout
    assert f"DRYRUN: cp {tmp_path}/MCB_mods/mcb_seeding.F90 SourceMods/src.cam/." in result.stdout


def test_reads_enso_mcb_config_yaml_when_no_config_file_is_given(tmp_path):
    (tmp_path / "enso_mcb_config.yaml").write_text(
        open(write_config(tmp_path, "la_nina", "1051", "003")).read())

    result = run_script(cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert "LNSO_JJASONDJF_375cm3.1051.branch.000" in result.stdout


def test_fails_before_creating_anything_without_srcdir(tmp_path):
    result = run_script(write_config(tmp_path, "la_nina", "1051", "003", srcdir=False))

    assert result.returncode != 0
    assert "srcdir" in result.stderr
    assert "create_newcase" not in result.stdout


def test_fails_before_creating_anything_on_an_invalid_config(tmp_path):
    path = write_config(tmp_path, "la_nina", "1051", "003")
    pathlib.Path(path).write_text(open(path).read().replace('"la_nina"', '"la_nino"'))

    result = run_script(path)

    assert result.returncode != 0
    assert "la_nino" in result.stderr
    assert "create_newcase" not in result.stdout
