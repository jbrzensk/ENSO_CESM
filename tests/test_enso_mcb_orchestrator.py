import textwrap

import pytest

import enso_mcb_jobs as jobs
import enso_mcb_orchestrator as orch
from enso_mcb_state import CycleState, Stage, load_state, save_state


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(textwrap.dedent(f"""\
        ens: "1051"
        resoln: "f09_g17"
        compset: "BSSP370smbb"
        project: "UCSD0083"
        tagdir: "/tmp/tagdir"
        caseroot: "{tmp_path}/cases"
        scratchroot: "{tmp_path}/scratch"
        climatology_sst_dir: "{tmp_path}/sst_tseries"
        climatology_cache_dir: "{tmp_path}/climatology_cache"
        climatology_forcing_variant: "smbb"
        climatology_member_ordinal: "003"
        build_climatology_script: "build_climatology.py"
        warming_threshold_c: 1.0
        end_year: 2100
        python_exe: "python3"
        check_warming_script: "check_warming.py"
        create_branch_case_script: "create_branch_case.sh"
        orchestrator_wrapper_script: "orchestrator_wrapper.sh"
        orchestrator_queue: "main"
    """))
    return str(path)


@pytest.fixture
def la_nina_config_file(config_file, tmp_path):
    """The same deployment watching for La Nina instead."""
    path = tmp_path / "la_nina.yaml"
    text = open(config_file).read()
    text = text.replace('warming_threshold_c: 1.0\n', 'cooling_threshold_c: -1.0\n')
    text = text.replace('check_warming_script: "check_warming.py"\n',
                        'check_cooling_script: "check_cooling.py"\n')
    path.write_text('event: "la_nina"\n' + text)
    return str(path)


@pytest.fixture
def state_file(tmp_path):
    path = tmp_path / "state.json"
    save_state(str(path), CycleState(
        lineage_name="enso_mcb_1051", case_name="branch.008",
        stage=Stage.RUNNING, branch_number=8, year=2054,
    ))
    return str(path)


def test_run_cycle_branches_to_mcb_on_when_warming_detected(monkeypatch, config_file, state_file):
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2054, "anomaly_c": 1.4, "warming": True})
    branch_args = {}
    monkeypatch.setattr(jobs, "create_branch_case",
                         lambda *a, **k: branch_args.update(args=a, kwargs=k) or "/cases/branch.009")
    monkeypatch.setattr(jobs, "submit_case", lambda casedir: "11111")
    submitted_self = {}
    monkeypatch.setattr(jobs, "submit_orchestrator_self",
                         lambda wrapper, job_id, sf, cf, project=None, queue=None,
                                job_name=None:
                             submitted_self.update(
                                 wrapper=wrapper, job_id=job_id, state_file=sf,
                                 config_file=cf, project=project, queue=queue,
                                 job_name=job_name))

    orch.run_cycle(state_file, config_file)

    new_state = load_state(state_file)
    assert new_state.stage == Stage.MCB_ON
    assert new_state.case_name == "branch.009"
    assert new_state.branch_number == 9
    assert new_state.year == 2054
    assert submitted_self["job_id"] == "11111"
    assert submitted_self["project"] == "UCSD0083"
    assert submitted_self["queue"] == "main"
    assert submitted_self["job_name"] == "enso_mcb_1051"


def test_run_cycle_derives_climatology_member_from_ens_and_ordinal_and_passes_result_through(
        monkeypatch, config_file, state_file, tmp_path):
    climatology_calls = {}
    monkeypatch.setattr(jobs, "build_climatology",
                         lambda *a, **k: climatology_calls.update(args=a) or "/cache/nino34_climatology.nc")
    warming_calls = {}
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: warming_calls.update(args=a) or
                             {"year": 2054, "anomaly_c": 0.2, "warming": False})
    monkeypatch.setattr(jobs, "resubmit_case", lambda casedir, stop_n: "22222")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, config_file)

    (python_exe, script, sst_dir, member, variant, year, cache_dir) = climatology_calls["args"]
    assert member == "LE2-1051.003"  # derived from config's ens "1051" + climatology_member_ordinal "003"
    assert variant == "smbb"
    assert year == 2054
    assert script == "build_climatology.py"

    (_, _, history_files_arg, climatology_file_arg, year_arg, _) = warming_calls["args"]
    assert climatology_file_arg == "/cache/nino34_climatology.nc"
    assert year_arg == 2054
    # DJF 2054: Dec 2054, Jan 2055, Feb 2055 from the current case's archive.
    hist = f"{tmp_path}/scratch/archive/branch.008/ocn/hist"
    assert history_files_arg == [
        f"{hist}/branch.008.pop.h.2054-12.nc",
        f"{hist}/branch.008.pop.h.2055-01.nc",
        f"{hist}/branch.008.pop.h.2055-02.nc",
    ]


def test_run_cycle_passes_every_configured_value_to_create_branch_case(
        monkeypatch, config_file, state_file, tmp_path):
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2054, "anomaly_c": 1.4, "warming": True})
    captured = {}
    monkeypatch.setattr(jobs, "create_branch_case",
                         lambda *a: captured.update(args=a) or "/cases/branch.009")
    monkeypatch.setattr(jobs, "submit_case", lambda casedir: "11111")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, config_file)

    (script, ens, refcase, branch_number, startdate, stop_n, mcb_on, caseroot,
     resoln, compset, project, tagdir, scratchroot, case_tag) = captured["args"]
    assert script == "create_branch_case.sh"
    assert ens == "1051"
    assert refcase == "branch.008"
    assert branch_number == 9
    assert startdate == "2054-06-01"
    assert (stop_n, mcb_on) == (9, True)
    assert caseroot == f"{tmp_path}/cases"
    assert resoln == "f09_g17"
    assert compset == "BSSP370smbb"
    assert project == "UCSD0083"
    assert tagdir == "/tmp/tagdir"
    assert scratchroot == f"{tmp_path}/scratch"
    assert case_tag == "ENSO_JJASONDJF_375cm3"


def test_run_cycle_resubmits_next_year_when_no_warming(monkeypatch, config_file, state_file):
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2054, "anomaly_c": 0.2, "warming": False})
    resubmits = []
    monkeypatch.setattr(jobs, "resubmit_case",
                         lambda casedir, stop_n: resubmits.append(stop_n) or "22222")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, config_file)

    new_state = load_state(state_file)
    assert new_state.stage == Stage.RUNNING
    assert new_state.case_name == "branch.008"
    assert new_state.year == 2055
    assert resubmits == [12]


def test_la_nina_lineage_runs_the_cooling_check_and_branches_on_cooling(
        monkeypatch, la_nina_config_file, state_file):
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    check_calls = []
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a: check_calls.append(a) or
                             {"year": 2054, "anomaly_c": -1.3, "cooling": True})
    branch_args = []
    monkeypatch.setattr(jobs, "create_branch_case",
                         lambda *a: branch_args.append(a) or "/cases/branch.009")
    monkeypatch.setattr(jobs, "submit_case", lambda casedir: "11111")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, la_nina_config_file)

    (_, script, _, _, year, threshold) = check_calls[0]
    assert (script, year, threshold) == ("check_cooling.py", 2054, -1.0)
    assert branch_args[0][-1] == "LNSO_JJASONDJF_375cm3"
    new_state = load_state(state_file)
    assert new_state.stage == Stage.MCB_ON
    assert new_state.branch_number == 9


def test_la_nina_lineage_runs_the_next_year_when_not_cool_enough(
        monkeypatch, la_nina_config_file, state_file):
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a: {"year": 2054, "anomaly_c": -0.6, "cooling": False})
    resubmits = []
    monkeypatch.setattr(jobs, "resubmit_case",
                         lambda casedir, stop_n: resubmits.append(stop_n) or "22222")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, la_nina_config_file)

    new_state = load_state(state_file)
    assert (new_state.stage, new_state.year) == (Stage.RUNNING, 2055)
    assert resubmits == [12]


def test_run_cycle_fails_clearly_when_the_check_does_not_report_the_event(
        monkeypatch, la_nina_config_file, state_file):
    """check_cooling_script pointed at check_warming.py by mistake."""
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a: {"year": 2054, "anomaly_c": 0.2, "warming": False})
    monkeypatch.setattr(jobs, "resubmit_case", lambda casedir, stop_n: "22222")
    submitted_self = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: submitted_self.append(True))

    with pytest.raises(ValueError, match="'cooling'"):
        orch.run_cycle(state_file, la_nina_config_file)

    assert submitted_self == []


def test_run_cycle_chains_the_next_job_with_the_config_files_absolute_path(
        monkeypatch, config_file, state_file, tmp_path):
    """The next job may start in another directory than this one's; a
    relative config path must still name the same file there."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a: {"year": 2054, "anomaly_c": 0.2, "warming": False})
    monkeypatch.setattr(jobs, "resubmit_case", lambda casedir, stop_n: "22222")
    chained = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self",
                         lambda wrapper, job_id, sf, cf, project=None, queue=None,
                                job_name=None:
                             chained.append((sf, cf)))

    orch.run_cycle(state_file, "config.yaml")

    assert chained == [(state_file, f"{tmp_path}/config.yaml")]


def test_run_cycle_flips_mcb_off_and_runs_next_year_after_mcb_segment(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "state.json"
    save_state(str(state_path), CycleState(
        lineage_name="l", case_name="branch.009", stage=Stage.MCB_ON,
        branch_number=9, year=2054,
    ))
    calls = []
    monkeypatch.setattr(jobs, "flip_mcb_off", lambda casedir: calls.append(("flip", casedir)))
    monkeypatch.setattr(jobs, "resubmit_case",
                         lambda casedir, stop_n: calls.append(("resubmit", casedir, stop_n)) or "33333")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(str(state_path), config_file)

    new_state = load_state(str(state_path))
    assert new_state.stage == Stage.RUNNING
    assert new_state.year == 2055
    assert new_state.case_name == "branch.009"
    casedir = f"{tmp_path}/cases/branch.009"
    assert calls == [("flip", casedir), ("resubmit", casedir, 12)]


def test_run_cycle_prunes_restarts_of_finished_case_before_branching(
        monkeypatch, config_file, state_file, tmp_path):
    rest_dir = tmp_path / "scratch" / "archive" / "branch.008" / "rest"
    for name in ("2054-03-01-00000", "2054-06-01-00000", "2054-07-01-00000",
                 "2055-02-01-00000", "2055-03-01-00000"):
        (rest_dir / name).mkdir(parents=True)
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2054, "anomaly_c": 1.4, "warming": True})
    june_restart_at_branch = []
    monkeypatch.setattr(jobs, "create_branch_case",
                         lambda *a: june_restart_at_branch.append(
                             (rest_dir / "2054-06-01-00000").is_dir()) or "/cases/branch.009")
    monkeypatch.setattr(jobs, "submit_case", lambda casedir: "11111")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(state_file, config_file)

    assert june_restart_at_branch == [True]
    assert sorted(p.name for p in rest_dir.iterdir()) == [
        "2054-03-01-00000", "2054-06-01-00000", "2055-03-01-00000",
    ]


def test_run_cycle_prunes_the_mcb_branch_case_after_its_segment(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "state.json"
    save_state(str(state_path), CycleState(
        lineage_name="l", case_name="branch.009", stage=Stage.MCB_ON,
        branch_number=9, year=2054,
    ))
    pruned = []
    monkeypatch.setattr(jobs, "prune_restart_dirs", lambda rest_dir: pruned.append(rest_dir) or [])
    monkeypatch.setattr(jobs, "flip_mcb_off", lambda casedir: None)
    monkeypatch.setattr(jobs, "resubmit_case", lambda casedir, stop_n: "33333")
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.run_cycle(str(state_path), config_file)

    assert pruned == [f"{tmp_path}/scratch/archive/branch.009/rest"]


def test_run_cycle_continues_when_pruning_restarts_fails(monkeypatch, config_file, state_file):
    def failing_prune(rest_dir):
        raise PermissionError(13, "Permission denied", rest_dir)
    monkeypatch.setattr(jobs, "prune_restart_dirs", failing_prune)
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2054, "anomaly_c": 0.2, "warming": False})
    monkeypatch.setattr(jobs, "resubmit_case", lambda casedir, stop_n: "22222")
    submitted_self = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: submitted_self.append(True))

    orch.run_cycle(state_file, config_file)

    new_state = load_state(state_file)
    assert new_state.stage == Stage.RUNNING
    assert new_state.year == 2055
    assert submitted_self == [True]


def test_run_cycle_stops_and_marks_done_past_end_year(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "state.json"
    save_state(str(state_path), CycleState(
        lineage_name="l", case_name="branch.008", stage=Stage.RUNNING,
        branch_number=8, year=2100,
    ))
    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check",
                         lambda *a, **k: {"year": 2100, "anomaly_c": 0.1, "warming": False})
    submitted_self = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: submitted_self.append(True))

    orch.run_cycle(str(state_path), config_file)

    new_state = load_state(str(state_path))
    assert new_state.stage == Stage.DONE
    assert submitted_self == []


@pytest.mark.parametrize("terminal_stage", [Stage.FAILED, Stage.DONE])
def test_run_cycle_does_nothing_for_terminal_states(monkeypatch, config_file, tmp_path,
                                                    terminal_stage):
    state_path = tmp_path / "state.json"
    save_state(str(state_path), CycleState(
        lineage_name="l", case_name="branch.008", stage=terminal_stage,
        branch_number=8, year=2060,
    ))
    calls = []
    for name in ("build_climatology", "run_event_check", "create_branch_case", "submit_case",
                 "resubmit_case", "flip_mcb_off",
                 "configure_case_for_orchestration", "submit_orchestrator_self",
                 "prune_restart_dirs"):
        monkeypatch.setattr(jobs, name,
                            lambda *a, _name=name, **k: calls.append(_name) or {})

    orch.run_cycle(str(state_path), config_file)

    assert calls == []
    assert load_state(str(state_path)).stage == terminal_stage


def bootstrap_recorder(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "configure_case_for_orchestration",
                         lambda casedir: calls.append(("configure", casedir)))
    monkeypatch.setattr(jobs, "resubmit_case",
                         lambda casedir, stop_n: calls.append(("resubmit_case", casedir, stop_n)) or "44444")
    return calls


def test_bootstrap_creates_initial_state_and_submits_first_segment(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "bootstrap_state.json"
    calls = bootstrap_recorder(monkeypatch)
    submitted_self = {}
    monkeypatch.setattr(jobs, "submit_orchestrator_self",
                         lambda wrapper, job_id, sf, cf, project=None, queue=None,
                                job_name=None:
                             submitted_self.update(job_id=job_id, config_file=cf,
                                                   project=project, queue=queue,
                                                   job_name=job_name))

    orch.bootstrap(str(state_path), config_file, "enso_mcb_1051", "initial-case", 2050)

    new_state = load_state(str(state_path))
    assert new_state.lineage_name == "enso_mcb_1051"
    assert new_state.case_name == "initial-case"
    assert new_state.stage == Stage.RUNNING
    assert new_state.branch_number == 0
    assert new_state.year == 2050
    # The pipeline-required XML settings must be applied before the first submission.
    assert [call[0] for call in calls] == ["configure", "resubmit_case"]
    assert calls[0][1].endswith("/cases/initial-case")
    assert calls[1] == ("resubmit_case", calls[1][1], 12)
    assert submitted_self["job_id"] == "44444"
    assert submitted_self["config_file"] == config_file
    assert submitted_self["job_name"] == "enso_mcb_1051"
    assert submitted_self["project"] == "UCSD0083"
    assert submitted_self["queue"] == "main"


def test_bootstrap_records_non_default_branch_number(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "bootstrap_state.json"
    bootstrap_recorder(monkeypatch)
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)

    orch.bootstrap(str(state_path), config_file, "enso_mcb_1051", "branch.009", 2054,
                   branch_number=9)

    assert load_state(str(state_path)).branch_number == 9


def test_main_bootstrap_threads_branch_number_from_cli(monkeypatch, config_file, tmp_path):
    state_path = tmp_path / "bootstrap_state.json"
    bootstrap_recorder(monkeypatch)
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)
    monkeypatch.setattr("sys.argv", [
        "enso_mcb_orchestrator.py",
        "--state-file", str(state_path), "--config-file", config_file,
        "--bootstrap", "--lineage-name", "enso_mcb_1051",
        "--initial-refcase", "branch.009", "--start-year", "2054",
        "--branch-number", "9",
    ])

    orch.main()

    assert load_state(str(state_path)).branch_number == 9


def test_bootstrap_refuses_when_state_file_already_exists(monkeypatch, config_file, state_file):
    """A second bootstrap would resubmit the case and start a second
    orchestrator chain alongside the one already driving it."""
    calls = bootstrap_recorder(monkeypatch)
    submitted_self = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: submitted_self.append(True))
    before = open(state_file).read()

    with pytest.raises(orch.StateFileExistsError, match="already exists"):
        orch.bootstrap(state_file, config_file, "enso_mcb_1051", "initial-case", 2050)

    assert open(state_file).read() == before
    assert calls == []
    assert submitted_self == []


def test_main_bootstrap_refusal_does_not_mark_existing_lineage_failed(monkeypatch, config_file, state_file):
    """The refusal must not go through mark_failed: the existing state file
    belongs to a lineage that may be running fine."""
    bootstrap_recorder(monkeypatch)
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)
    monkeypatch.setattr("sys.argv", [
        "enso_mcb_orchestrator.py",
        "--state-file", state_file, "--config-file", config_file,
        "--bootstrap", "--lineage-name", "enso_mcb_1051",
        "--initial-refcase", "initial-case", "--start-year", "2050",
    ])
    before = open(state_file).read()

    with pytest.raises(SystemExit) as exc_info:
        orch.main()

    assert exc_info.value.code != 0
    assert open(state_file).read() == before
    assert load_state(state_file).stage == Stage.RUNNING


def test_main_marks_failed_and_does_not_resubmit_on_error(monkeypatch, config_file, state_file):
    def boom(*a, **k):
        raise RuntimeError("case.submit blew up")

    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check", boom)
    submitted_self = []
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: submitted_self.append(True))
    monkeypatch.setattr(
        "sys.argv",
        ["enso_mcb_orchestrator.py", "--state-file", state_file, "--config-file", config_file],
    )

    with pytest.raises(SystemExit) as exc_info:
        orch.main()

    assert exc_info.value.code == 1
    new_state = load_state(state_file)
    assert new_state.stage == Stage.FAILED
    assert submitted_self == []


def test_main_records_failing_stage_and_reason(monkeypatch, config_file, state_file):
    def boom(*a, **k):
        raise RuntimeError("check_warming.py failed: history file not found")

    monkeypatch.setattr(jobs, "build_climatology", lambda *a, **k: "/fake/climatology.nc")
    monkeypatch.setattr(jobs, "run_event_check", boom)
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)
    monkeypatch.setattr(
        "sys.argv",
        ["enso_mcb_orchestrator.py", "--state-file", state_file, "--config-file", config_file],
    )

    with pytest.raises(SystemExit):
        orch.main()

    new_state = load_state(state_file)
    assert new_state.stage == Stage.FAILED
    assert new_state.failed_from_stage == Stage.RUNNING
    assert "history file not found" in new_state.failure_reason


def test_mark_failed_preserves_original_stage_when_called_twice(tmp_path):
    state_path = tmp_path / "state.json"
    save_state(str(state_path), CycleState(
        lineage_name="l", case_name="branch.009", stage=Stage.MCB_ON,
        branch_number=9, year=2054,
    ))

    orch.mark_failed(str(state_path), RuntimeError("first failure"))
    orch.mark_failed(str(state_path), RuntimeError("second failure"))

    state = load_state(str(state_path))
    assert state.stage == Stage.FAILED
    assert state.failed_from_stage == Stage.MCB_ON
    assert "second failure" in state.failure_reason


def test_main_bootstrap_threads_stop_n_from_cli(monkeypatch, config_file, tmp_path):
    """A case sitting at Jan 1 Y+1 needs only Jan-Feb (stop-n 2) to reach
    Mar 1 Y+1, where DJF season Y can be checked."""
    state_path = tmp_path / "bootstrap_state.json"
    calls = bootstrap_recorder(monkeypatch)
    monkeypatch.setattr(jobs, "submit_orchestrator_self", lambda *a, **k: None)
    monkeypatch.setattr("sys.argv", [
        "enso_mcb_orchestrator.py",
        "--state-file", str(state_path), "--config-file", config_file,
        "--bootstrap", "--lineage-name", "enso_mcb_1091r",
        "--initial-refcase", "branch.000", "--start-year", "2032",
        "--stop-n", "2",
    ])

    orch.main()

    assert calls[-1] == ("resubmit_case", calls[-1][1], 2)
    state = load_state(str(state_path))
    assert (state.stage, state.year, state.branch_number) == (Stage.RUNNING, 2032, 0)
