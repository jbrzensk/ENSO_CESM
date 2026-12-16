import json
import subprocess

import pytest

import enso_mcb_jobs as jobs


class FakeCompletedProcess:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def make_fake_run(calls, handler=None):
    """Build a subprocess.run stand-in matching how enso_mcb_jobs calls it."""

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        calls.append((cmd, cwd))
        if handler is not None:
            return handler(cmd, cwd, env)
        return FakeCompletedProcess()

    return fake_run


CREATE_BRANCH_ARGS = (
    "create_branch_case.sh", "1051", "refcase-1", 9, "2054-06-01", 3, True,
    "/glade/work/jabrzenski/cases",
    "f09_g17", "BSSP370smbb", "UCSD0083",
    "/glade/work/jabrzenski/cesm_tags/cesm2.1.5",
    "/glade/derecho/scratch/jabrzenski",
    "LNSO_JJASONDJF_375cm3",
)


def test_parse_last_job_id_extracts_numeric_id():
    assert jobs.parse_last_job_id("12345.desched1\n") == "12345"


def test_parse_last_job_id_raises_on_empty_output():
    with pytest.raises(ValueError, match="no output"):
        jobs.parse_last_job_id("")


def test_parse_last_job_id_raises_on_unparseable_line():
    with pytest.raises(ValueError, match="could not parse"):
        jobs.parse_last_job_id("submission failed\n")


def test_parse_last_job_id_prefers_archive_line_over_later_lines():
    output = (
        "Submitting job script case.run\n"
        "Submitted job case.run with id 12345.desched1\n"
        "Submitting job script case.st_archive\n"
        "Submitted job case.st_archive with id 12346.desched1\n"
        "Submitted job case.run with id 12345.desched1\n"
    )

    # The archive job's ID wins even though it is not the last line: depending
    # on the run job would let the orchestrator start before archiving is done.
    assert jobs.parse_last_job_id(output) == "12346"


def test_parse_last_job_id_uses_archive_line_when_it_is_last():
    output = (
        "Submitted job case.run with id 12345.desched1\n"
        "Submitted job case.st_archive with id 12346.desched1\n"
    )

    assert jobs.parse_last_job_id(output) == "12346"


def test_parse_last_job_id_falls_back_to_last_line_without_archive_line():
    output = "Submitting job script case.run\n55555.desched1\n"

    assert jobs.parse_last_job_id(output) == "55555"


def test_parse_last_job_id_ignores_archive_paths_in_non_submission_lines():
    output = (
        "Setting DOUT_S_ROOT to /glade/derecho/scratch/jabrzenski/archive/"
        "b.e21.BSSP370smbb.f09_g17.ENSO_JJASONDJF_375cm3.1051.branch.009\n"
        "Submitted job id is 12346.desched1\n"
    )

    # The DOUT_S_ROOT line contains "archive" only as a path component, and
    # JOB_ID_RE would match "21" out of "b.e21." if it were treated as a
    # candidate. The real job ID is on the following line.
    assert jobs.parse_last_job_id(output) == "12346"


def test_parse_last_job_id_prefers_st_archive_line_despite_archive_paths():
    output = (
        "Setting DOUT_S_ROOT to /glade/derecho/scratch/jabrzenski/archive/"
        "b.e21.BSSP370smbb.f09_g17.ENSO_JJASONDJF_375cm3.1051.branch.009\n"
        "Submitted job case.run with id 12345.desched1\n"
        "Submitted job case.st_archive with id 12346.desched1\n"
        "Submitting job script case.run\n"
    )

    assert jobs.parse_last_job_id(output) == "12346"


def test_submit_case_returns_parsed_job_id(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(
        calls, lambda cmd, cwd, env: FakeCompletedProcess(
            stdout="Submitted job: 55555.derecho\n"),
    ))

    assert jobs.submit_case("/fake/case") == "55555"
    assert calls == [(["./case.submit"], "/fake/case")]


def test_resubmit_case_sets_stop_n_and_continue_run_then_submits(monkeypatch):
    calls = []

    def handler(cmd, cwd, env):
        if cmd[0] == "./case.submit":
            return FakeCompletedProcess(stdout="99999.derecho\n")
        return FakeCompletedProcess()

    monkeypatch.setattr(subprocess, "run", make_fake_run(calls, handler))

    job_id = jobs.resubmit_case("/fake/case", 12)

    assert [cmd for cmd, _ in calls] == [
        ["./xmlchange", "STOP_N=12"],
        ["./xmlchange", "CONTINUE_RUN=TRUE"],
        ["./case.submit"],
    ]
    assert all(cwd == "/fake/case" for _, cwd in calls)
    assert job_id == "99999"


def test_set_continue_run_false_sets_false(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(calls))

    jobs.set_continue_run("/fake/case", False)

    assert calls == [(["./xmlchange", "CONTINUE_RUN=FALSE"], "/fake/case")]


def test_configure_case_for_orchestration_forces_pipeline_xml_settings(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(calls))

    jobs.configure_case_for_orchestration("/fake/case")

    assert [cmd for cmd, _ in calls] == [
        ["./xmlchange", "RESUBMIT=0"],
        ["./xmlchange", "STOP_OPTION=nmonths"],
        ["./xmlchange", "DOUT_S=TRUE"],
        ["./xmlchange", "REST_OPTION=nmonths"],
        ["./xmlchange", "REST_N=1"],
        ["./xmlchange", "DOUT_S_SAVE_INTERIM_RESTART_FILES=TRUE"],
    ]
    assert all(cwd == "/fake/case" for _, cwd in calls)


def test_configure_case_for_orchestration_leaves_continue_run_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(calls))

    jobs.configure_case_for_orchestration("/fake/case")

    # An adopted case has run history, so CONTINUE_RUN must end up TRUE.
    # resubmit_case sets it; forcing FALSE here would leave a window where
    # the case is configured to re-initialize over that history.
    assert not any("CONTINUE_RUN" in arg for cmd, _ in calls for arg in cmd)


def test_flip_mcb_off_replaces_namelist_line(tmp_path, monkeypatch):
    nl_path = tmp_path / "user_nl_cam"
    nl_path.write_text("some_other_var = 1\nMCB_seeding_amt = 1\n")

    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(calls))

    jobs.flip_mcb_off(str(tmp_path))

    content = nl_path.read_text()
    assert "MCB_seeding_amt = 0" in content
    assert content.count("MCB_seeding_amt") == 1
    assert "some_other_var = 1" in content
    assert calls == [(["./preview_namelists"], str(tmp_path))]


def test_failed_command_error_includes_captured_stdout_and_stderr(monkeypatch):
    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        raise subprocess.CalledProcessError(
            2, cmd,
            output="ERROR: xmlchange output detail\n",
            stderr="ERROR: STOP_N is not a valid xml id\n",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError) as exc_info:
        jobs.set_stop_n("/fake/case", 12)

    message = str(exc_info.value)
    assert "STOP_N is not a valid xml id" in message
    assert "xmlchange output detail" in message
    assert "exit status 2" in message
    assert "/fake/case" in message


def test_submit_case_failure_error_includes_captured_output(monkeypatch):
    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        raise subprocess.CalledProcessError(
            1, cmd, output="", stderr="ERROR: Case is not built\n",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="Case is not built"):
        jobs.submit_case("/fake/case")


def test_create_branch_case_failure_error_includes_build_log(monkeypatch):
    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        raise subprocess.CalledProcessError(
            1, cmd, output="##### setting up case #####\nBuild failed in cam\n", stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="Build failed in cam"):
        jobs.create_branch_case(*CREATE_BRANCH_ARGS)


def test_submit_orchestrator_self_failure_error_includes_qsub_stderr(monkeypatch):
    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        raise subprocess.CalledProcessError(
            1, cmd, output="", stderr="qsub: Unknown queue\n",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="Unknown queue"):
        jobs.submit_orchestrator_self(
            "orchestrator_wrapper.sh", "55555", "/glade/work/state.json",
            "/glade/work/lnso_1051.yaml",
        )


def test_build_climatology_invokes_script_when_not_cached(tmp_path, monkeypatch):
    cache_dir = tmp_path / "cache"
    captured = {}

    def fake_run(cmd, capture_output, text):
        captured["cmd"] = cmd
        return FakeCompletedProcess(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = jobs.build_climatology(
        "python3", "build_climatology.py", "/sst/dir", "LE2-1011.001", "smbb", 2045,
        str(cache_dir),
    )

    expected_output = str(cache_dir / "nino34_climatology_DJF_smbb_LE2-1011.001_2045.nc")
    assert result == expected_output
    assert captured["cmd"] == [
        "python3", "build_climatology.py",
        "--sst-dir", "/sst/dir", "--member", "LE2-1011.001",
        "--forcing-variant", "smbb",
        "--year", "2045", "--output", expected_output,
    ]
    # build_climatology() creates the cache directory itself.
    assert cache_dir.is_dir()


def test_build_climatology_cache_key_includes_forcing_variant(tmp_path, monkeypatch):
    """Two different forcing variants for the same member/year must not
    collide on the same cache file -- each is a genuinely different result."""
    cache_dir = tmp_path
    calls = []

    def fake_run(cmd, capture_output, text):
        calls.append(cmd)
        return FakeCompletedProcess(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    smbb_path = jobs.build_climatology(
        "python3", "build_climatology.py", "/sst/dir", "LE2-1011.001", "smbb", 2045,
        str(cache_dir),
    )
    cmip6_path = jobs.build_climatology(
        "python3", "build_climatology.py", "/sst/dir", "LE2-1011.001", "cmip6", 2045,
        str(cache_dir),
    )

    assert smbb_path != cmip6_path
    assert len(calls) == 2  # neither run was skipped as "already cached"


def test_build_climatology_skips_rebuild_when_cache_file_already_exists(tmp_path, monkeypatch):
    cache_dir = tmp_path
    output_path = cache_dir / "nino34_climatology_DJF_smbb_LE2-1011.001_2045.nc"
    output_path.write_text("already built")

    def fake_run(*a, **k):
        raise AssertionError("subprocess.run should not be called when the cache file exists")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = jobs.build_climatology(
        "python3", "build_climatology.py", "/sst/dir", "LE2-1011.001", "smbb", 2045,
        str(cache_dir),
    )

    assert result == str(output_path)


def test_build_climatology_raises_on_nonzero_exit(monkeypatch, tmp_path):
    def fake_run(cmd, capture_output, text):
        return FakeCompletedProcess(stderr="no SST tseries files found", returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="no SST tseries files found"):
        jobs.build_climatology(
            "python3", "build_climatology.py", "/sst/dir", "LE2-1011.001", "smbb", 2045,
            str(tmp_path / "cache"),
        )


HIST_FILES = ["hist.2054-12.nc", "hist.2055-01.nc", "hist.2055-02.nc"]


def test_run_event_check_parses_json_stdout(monkeypatch):
    captured = {}

    def fake_run(cmd, capture_output, text):
        captured["cmd"] = cmd
        return FakeCompletedProcess(
            stdout=json.dumps({"year": 2054, "anomaly_c": 1.3, "warming": True}),
            returncode=0,
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = jobs.run_event_check("python3", "check_warming.py", HIST_FILES, "clim.nc", 2054, 1.0)

    assert result == {"year": 2054, "anomaly_c": 1.3, "warming": True}
    assert captured["cmd"] == [
        "python3", "check_warming.py",
        "--history-files", *HIST_FILES,
        "--climatology-file", "clim.nc",
        "--year", "2054", "--threshold", "1.0",
    ]


def test_run_event_check_raises_on_nonzero_exit(monkeypatch):
    def fake_run(cmd, capture_output, text):
        return FakeCompletedProcess(stderr="boom", returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="boom"):
        jobs.run_event_check("python3", "check_warming.py", HIST_FILES, "clim.nc", 2054, 1.0)


def test_run_event_check_runs_the_cooling_check_with_a_negative_threshold(monkeypatch):
    captured = {}

    def fake_run(cmd, capture_output, text):
        captured["cmd"] = cmd
        return FakeCompletedProcess(
            stdout=json.dumps({"year": 2054, "anomaly_c": -1.2, "cooling": True}),
            returncode=0,
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = jobs.run_event_check("python3", "check_cooling.py", HIST_FILES, "clim.nc", 2054, -1.0)

    assert result == {"year": 2054, "anomaly_c": -1.2, "cooling": True}
    assert captured["cmd"] == [
        "python3", "check_cooling.py",
        "--history-files", *HIST_FILES,
        "--climatology-file", "clim.nc",
        "--year", "2054", "--threshold", "-1.0",
    ]


def test_run_event_check_failure_names_the_script_that_failed(monkeypatch):
    """The message becomes the lineage's failure_reason, so it must name the
    check that actually ran."""
    def fake_run(cmd, capture_output, text):
        return FakeCompletedProcess(stderr="missing history file", returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="check_cooling.py failed"):
        jobs.run_event_check("python3", "/repo/check_cooling.py", HIST_FILES, "clim.nc",
                             2054, -1.0)


def test_create_branch_case_returns_parsed_casedir(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["env"] = env
        return FakeCompletedProcess(
            stdout="##### done #####\nCASEDIR=/glade/work/jabrzenski/cases/branch.009\n"
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    casedir = jobs.create_branch_case(*CREATE_BRANCH_ARGS)

    assert casedir == "/glade/work/jabrzenski/cases/branch.009"
    env = captured["env"]
    assert env["REFCASE"] == "refcase-1"
    assert env["MCB_ON"] == "1"


def test_create_branch_case_passes_every_configurable_variable(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["env"] = env
        return FakeCompletedProcess(stdout="CASEDIR=/cases/branch.009\n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    jobs.create_branch_case(*CREATE_BRANCH_ARGS)

    env = captured["env"]
    assert env["ENS"] == "1051"
    assert env["BRANCH_NUMBER"] == "9"
    assert env["STARTDATE"] == "2054-06-01"
    assert env["STOP_N"] == "3"
    assert env["RESOLN"] == "f09_g17"
    assert env["COMPSET"] == "BSSP370smbb"
    assert env["PROJECT"] == "UCSD0083"
    assert env["CASE_TAG"] == "LNSO_JJASONDJF_375cm3"
    assert env["TAGDIR"] == "/glade/work/jabrzenski/cesm_tags/cesm2.1.5"
    assert env["CASEROOT"] == "/glade/work/jabrzenski/cases"
    assert env["SCRATCHROOT"] == "/glade/derecho/scratch/jabrzenski"


def test_create_branch_case_configured_values_override_ambient_environment(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["env"] = env
        return FakeCompletedProcess(stdout="CASEDIR=/cases/branch.009\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    # A stray PROJECT/CASEROOT in the PBS job environment must not reach the
    # script; only the explicitly configured values may. A stray DRY_RUN must
    # not silently turn the real build into a dry run.
    monkeypatch.setenv("PROJECT", "SOMEONE_ELSES_ALLOCATION")
    monkeypatch.setenv("CASEROOT", "/wrong/caseroot")
    monkeypatch.setenv("SCRATCHROOT", "/wrong/scratch")
    monkeypatch.setenv("MCB_ON", "0")
    monkeypatch.setenv("CASE_TAG", "ENSO_JJASONDJF_375cm3")
    monkeypatch.setenv("DRY_RUN", "1")

    jobs.create_branch_case(*CREATE_BRANCH_ARGS)

    env = captured["env"]
    assert env["PROJECT"] == "UCSD0083"
    assert env["CASEROOT"] == "/glade/work/jabrzenski/cases"
    assert env["SCRATCHROOT"] == "/glade/derecho/scratch/jabrzenski"
    assert env["MCB_ON"] == "1"
    assert env["CASE_TAG"] == "LNSO_JJASONDJF_375cm3"
    assert "DRY_RUN" not in env


def test_create_branch_case_passes_through_site_environment_for_cime(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["env"] = env
        return FakeCompletedProcess(stdout="CASEDIR=/cases/branch.009\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    # CIME's derecho config_machines.xml references site variables such as
    # $ENV{SCRATCH} and $ENV{CESMDATAROOT}; create_newcase fails with
    # "Undefined env var ..." without them. The build also needs the
    # compiler/MPI/module environment, so everything is passed through.
    monkeypatch.setenv("SCRATCH", "/glade/derecho/scratch/jabrzenski")
    monkeypatch.setenv("CESMDATAROOT", "/glade/campaign/cesm/cesmdata")
    monkeypatch.setenv("NCAR_ROOT_NETCDF", "/opt/netcdf")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    jobs.create_branch_case(*CREATE_BRANCH_ARGS)

    env = captured["env"]
    assert env["SCRATCH"] == "/glade/derecho/scratch/jabrzenski"
    assert env["CESMDATAROOT"] == "/glade/campaign/cesm/cesmdata"
    assert env["NCAR_ROOT_NETCDF"] == "/opt/netcdf"
    assert env["PATH"] == "/usr/bin:/bin"


def test_create_branch_case_raises_when_no_casedir_reported(monkeypatch):
    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        return FakeCompletedProcess(stdout="no casedir here\n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(ValueError, match="did not report a CASEDIR"):
        jobs.create_branch_case(*CREATE_BRANCH_ARGS)


def test_submit_orchestrator_self_builds_qsub_dependency_command(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["cmd"] = cmd
        return FakeCompletedProcess(stdout="66666.derecho\n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    job_id = jobs.submit_orchestrator_self(
        "orchestrator_wrapper.sh", "55555", "/glade/work/state.json",
        "/glade/work/lnso_1051.yaml",
    )

    assert captured["cmd"] == [
        "qsub", "-W", "depend=afterok:55555",
        "-v", "STATE_FILE=/glade/work/state.json,CONFIG_FILE=/glade/work/lnso_1051.yaml",
        "orchestrator_wrapper.sh",
    ]
    assert job_id == "66666.derecho"


def test_submit_orchestrator_self_passes_project_and_queue_when_given(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, capture_output=False, text=False, check=False):
        captured["cmd"] = cmd
        return FakeCompletedProcess(stdout="66666.derecho\n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    jobs.submit_orchestrator_self(
        "orchestrator_wrapper.sh", "55555", "/glade/work/state.json",
        "/glade/work/enso_mcb_config.yaml", project="UCSD0083", queue="develop",
    )

    assert captured["cmd"] == [
        "qsub", "-W", "depend=afterok:55555",
        "-A", "UCSD0083", "-q", "develop",
        "-v", "STATE_FILE=/glade/work/state.json,CONFIG_FILE=/glade/work/enso_mcb_config.yaml",
        "orchestrator_wrapper.sh",
    ]


def test_submit_orchestrator_self_names_the_job_after_the_lineage(monkeypatch):
    """With several lineages queued, qstat and the job's log file
    (<name>.o<jobid>) must say which lineage each job belongs to."""
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(
        calls, lambda cmd, cwd, env: FakeCompletedProcess(stdout="66666.derecho\n")))

    jobs.submit_orchestrator_self(
        "orchestrator_wrapper.sh", "55555", "/glade/work/state.json",
        "/glade/work/lnso_1051.yaml", job_name="lnso_mcb_1051")

    cmd = calls[0][0]
    assert cmd[cmd.index("-N") + 1] == "lnso_mcb_1051"


@pytest.mark.parametrize("lineage_name, job_name", [
    ("lnso mcb/1051", "lnso_mcb_1051"),   # PBS rejects spaces and slashes
    ("1051_lnso", "lineage_1051_lnso"),   # and a name not starting with a letter
])
def test_submit_orchestrator_self_makes_the_lineage_name_a_valid_job_name(
        monkeypatch, lineage_name, job_name):
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(
        calls, lambda cmd, cwd, env: FakeCompletedProcess(stdout="66666.derecho\n")))

    jobs.submit_orchestrator_self(
        "orchestrator_wrapper.sh", "55555", "/glade/work/state.json",
        "/glade/work/lnso_1051.yaml", job_name=lineage_name)

    cmd = calls[0][0]
    assert cmd[cmd.index("-N") + 1] == job_name


@pytest.mark.parametrize("state_file, config_file", [
    ("/glade/work/state,1.json", "/glade/work/enso_mcb_config.yaml"),
    ("/glade/work/state.json", "/glade/work/a,b.yaml"),
])
def test_submit_orchestrator_self_refuses_a_path_containing_a_comma(
        monkeypatch, state_file, config_file):
    """qsub -v splits its list on commas, so the next job would get a
    truncated path and a stray variable."""
    calls = []
    monkeypatch.setattr(subprocess, "run", make_fake_run(calls))

    with pytest.raises(ValueError, match="comma"):
        jobs.submit_orchestrator_self(
            "orchestrator_wrapper.sh", "55555", state_file, config_file)

    assert calls == []


def make_restart_dirs(rest_dir, names):
    for name in names:
        path = rest_dir / name
        path.mkdir(parents=True)
        (path / "rpointer.drv").write_text(name)


def test_prune_restart_dirs_keeps_june_march_and_newest(tmp_path):
    rest_dir = tmp_path / "rest"
    make_restart_dirs(rest_dir, [
        "2034-03-01-00000", "2034-04-01-00000", "2034-05-01-00000",
        "2034-06-01-00000", "2034-07-01-00000", "2035-02-01-00000",
        "2035-03-01-00000",
    ])

    removed = jobs.prune_restart_dirs(str(rest_dir))

    assert sorted(p.name for p in rest_dir.iterdir()) == [
        "2034-03-01-00000", "2034-06-01-00000", "2035-03-01-00000",
    ]
    assert removed == [str(rest_dir / name) for name in (
        "2034-04-01-00000", "2034-05-01-00000", "2034-07-01-00000", "2035-02-01-00000",
    )]


def test_prune_restart_dirs_keeps_newest_set_even_off_june_and_march(tmp_path):
    """A segment that stopped early must still be able to continue."""
    rest_dir = tmp_path / "rest"
    make_restart_dirs(rest_dir, ["2034-03-01-00000", "2034-05-01-00000", "2034-07-01-00000"])

    jobs.prune_restart_dirs(str(rest_dir))

    assert sorted(p.name for p in rest_dir.iterdir()) == ["2034-03-01-00000", "2034-07-01-00000"]


def test_prune_restart_dirs_ignores_entries_not_named_like_restart_sets(tmp_path):
    rest_dir = tmp_path / "rest"
    make_restart_dirs(rest_dir, [
        "2034-04-01-00000.bak", "notes", "2034-04-01", "2035-03-01-00000",
    ])
    (rest_dir / "2034-05-01-00000").write_text("a file, not a restart set")

    assert jobs.prune_restart_dirs(str(rest_dir)) == []
    assert sorted(p.name for p in rest_dir.iterdir()) == [
        "2034-04-01", "2034-04-01-00000.bak", "2034-05-01-00000", "2035-03-01-00000", "notes",
    ]


def test_prune_restart_dirs_never_follows_symlinks(tmp_path):
    rest_dir = tmp_path / "rest"
    make_restart_dirs(rest_dir, ["2035-03-01-00000"])
    target = tmp_path / "elsewhere"
    make_restart_dirs(target, ["2034-04-01-00000"])
    (rest_dir / "2034-04-01-00000").symlink_to(target / "2034-04-01-00000")

    assert jobs.prune_restart_dirs(str(rest_dir)) == []
    assert (rest_dir / "2034-04-01-00000").is_symlink()
    assert (target / "2034-04-01-00000" / "rpointer.drv").exists()


def test_prune_restart_dirs_missing_dir_deletes_nothing(tmp_path):
    assert jobs.prune_restart_dirs(str(tmp_path / "no_such_rest")) == []
