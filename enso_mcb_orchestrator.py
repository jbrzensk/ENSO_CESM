#!/usr/bin/env python3
import argparse
import logging
import os
import sys

import enso_mcb_jobs as jobs
from enso_mcb_config import EVENTS, load_config, member_name
from enso_mcb_decision import decide_transition
from enso_mcb_state import CycleState, Stage, load_state, save_state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("enso_mcb_orchestrator")


def history_file_paths(config: dict, case_name: str, year: int) -> list:
    """The archived POP monthly history files for DJF season `year`:
    December of `year`, then January and February of `year + 1`."""
    hist_dir = os.path.join(config["scratchroot"], "archive", case_name, "ocn", "hist")
    return [
        os.path.join(hist_dir, f"{case_name}.pop.h.{y:04d}-{m:02d}.nc")
        for y, m in ((year, 12), (year + 1, 1), (year + 1, 2))
    ]


def restart_dir_path(config: dict, case_name: str) -> str:
    """The archived restart sets of `case_name`, one directory per date."""
    return os.path.join(config["scratchroot"], "archive", case_name, "rest")


def event_detected(check_result: dict, result_key: str, script: str) -> bool:
    """The check's verdict for this lineage's event ("warming" or "cooling")."""
    if result_key not in check_result:
        raise ValueError(
            f"{script} reported {check_result}, with no {result_key!r} result; "
            "check that the config's check script matches its event")
    return bool(check_result[result_key])


def run_cycle(state_file: str, config_file: str) -> None:
    config = load_config(config_file)
    event = EVENTS[config["event"]]
    state = load_state(state_file)

    if state.stage in (Stage.FAILED, Stage.DONE):
        log.info("Lineage %s is in terminal stage %s; nothing to do.", state.lineage_name, state.stage)
        return

    # The segment that just finished archived a restart set for every month;
    # drop the ones no later cycle needs. Freeing disk is not worth halting
    # the chain over, so a failure here is logged and the cycle carries on.
    rest_dir = restart_dir_path(config, state.case_name)
    try:
        jobs.prune_restart_dirs(rest_dir)
    except OSError:
        log.exception("Could not prune restart sets in %s; continuing.", rest_dir)

    detected = None
    if state.stage == Stage.RUNNING:
        # Each lineage's climatology is built from the CESM2-LE ensemble
        # member matching its own `ens`, keeping every lineage's DJF
        # baseline consistent with its own background trajectory. The
        # ordinal suffix (LE2-{ens}.{ordinal}) is not derivable from `ens`
        # alone — CESM2-LE's macro-initialization scheme pairs specific
        # ordinals with specific `ens` values, confirmed per-lineage by a
        # real archive listing (see docs/RUNBOOK.md's pre-flight checklist)
        # rather than assumed.
        member = member_name(config)
        climatology_file = jobs.build_climatology(
            config["python_exe"], config["build_climatology_script"],
            config["climatology_sst_dir"], member,
            config["climatology_forcing_variant"], state.year,
            config["climatology_cache_dir"],
        )
        check_script = config[event.script_key]
        # Run either check_warming or chek_cooling
        check_result = jobs.run_event_check(
            config["python_exe"], check_script,
            history_file_paths(config, state.case_name, state.year),
            climatology_file, state.year, config[event.threshold_key],
        )
        log.info("%s check for %s year %s: %s", config["event"], state.case_name,
                 state.year, check_result)
        detected = event_detected(check_result, event.result_key, check_script)

    transition = decide_transition(state, detected, config["end_year"])

    if transition.action == "stop":
        state.stage = Stage.DONE
        save_state(state_file, state)
        log.info("Reached end year %s; lineage %s complete.", config["end_year"], state.lineage_name)
        return

    if transition.action == "branch_mcb_on":
        casedir = jobs.create_branch_case(
            config["create_branch_case_script"], config["ens"], transition.ref_case,
            transition.next_branch_number, transition.start_date, transition.stop_n,
            transition.mcb_on, config["caseroot"],
            config["resoln"], config["compset"], config["project"],
            config["tagdir"], config["scratchroot"], event.case_tag,
        )
        job_id = jobs.submit_case(casedir)
        state.case_name = os.path.basename(casedir)
        state.branch_number = transition.next_branch_number
    elif transition.action == "flip_mcb_off_resubmit":
        casedir = os.path.join(config["caseroot"], state.case_name)
        jobs.flip_mcb_off(casedir)
        job_id = jobs.resubmit_case(casedir, transition.stop_n)
    elif transition.action == "resubmit_running":
        casedir = os.path.join(config["caseroot"], state.case_name)
        job_id = jobs.resubmit_case(casedir, transition.stop_n)
    else:
        raise ValueError(f"Unknown transition action: {transition.action}")

    state.stage = transition.next_stage
    state.year = transition.next_year
    save_state(state_file, state)

    jobs.submit_orchestrator_self(
        config["orchestrator_wrapper_script"], job_id, state_file,
        os.path.abspath(config_file), config["project"], config["orchestrator_queue"],
        job_name=state.lineage_name,
    )


class StateFileExistsError(Exception):
    """Raised when bootstrapping onto a state file that already exists."""


def bootstrap(state_file: str, config_file: str, lineage_name: str,
              initial_refcase: str, start_year: int, branch_number: int = 0,
              stop_n: int = 12) -> None:
    """Adopt an existing case and submit its first segment.

    `start_year` is the lineage year Y whose DJF season is checked after the
    first segment, so that segment must end on Mar 1 of Y+1. A case sitting
    at Mar 1 Y needs the default stop_n=12; a case sitting at, e.g., Jan 1
    Y+1 needs stop_n=2.
    """
    # A second bootstrap would resubmit the case and start a second
    # orchestrator chain alongside the one already driving it. A state file
    # left by a bootstrap that failed before submitting anything must be
    # deleted by hand first (see docs/RUNBOOK.md, "If bootstrap fails").
    if os.path.exists(state_file):
        raise StateFileExistsError(
            f"state file {state_file} already exists: this lineage has already been "
            "bootstrapped. If it is left over from a bootstrap that failed before "
            "submitting anything, delete it and re-run (see docs/RUNBOOK.md, "
            "'If bootstrap fails')."
        )
    config = load_config(config_file)
    state = CycleState(
        lineage_name=lineage_name, case_name=initial_refcase,
        stage=Stage.RUNNING, branch_number=branch_number, year=start_year,
    )
    save_state(state_file, state)

    casedir = os.path.join(config["caseroot"], initial_refcase)
    # The adopted case was created outside this automation and may carry
    # settings (notably RESUBMIT>0) that conflict with orchestrated running,
    # so force the pipeline's requirements before the first submission.
    jobs.configure_case_for_orchestration(casedir)
    job_id = jobs.resubmit_case(casedir, stop_n)
    jobs.submit_orchestrator_self(
        config["orchestrator_wrapper_script"], job_id, state_file,
        os.path.abspath(config_file), config["project"], config["orchestrator_queue"],
        job_name=lineage_name,
    )


def mark_failed(state_file: str, error: BaseException = None) -> None:
    try:
        state = load_state(state_file)
        if state.stage != Stage.FAILED:
            # Preserve which stage the lineage was in: it is the one piece of
            # state an operator needs to resume the chain after a fix.
            state.failed_from_stage = state.stage
        if error is not None:
            state.failure_reason = f"{type(error).__name__}: {error}"
        state.stage = Stage.FAILED
        save_state(state_file, state)
    except Exception:
        log.exception("Could not record FAILED state for %s", state_file)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-file", required=True)
    parser.add_argument("--config-file", default="enso_mcb_config.yaml")
    parser.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--lineage-name")
    parser.add_argument("--initial-refcase")
    parser.add_argument("--start-year", type=int)
    parser.add_argument(
        "--branch-number", type=int, default=0,
        help="branch number of the case being bootstrapped from; the first MCB "
             "branch this lineage creates will be this number + 1 (default: 0)",
    )
    parser.add_argument(
        "--stop-n", type=int, default=12,
        help="months to run in the bootstrap segment; it must end on Mar 1 of "
             "start-year + 1 so the DJF check can run (default: 12, for a case "
             "sitting at Mar 1 of start-year)",
    )
    args = parser.parse_args()

    try:
        if args.bootstrap:
            if not (args.lineage_name and args.initial_refcase and args.start_year):
                parser.error("--bootstrap requires --lineage-name, --initial-refcase, and --start-year")
            bootstrap(args.state_file, args.config_file, args.lineage_name,
                      args.initial_refcase, args.start_year, args.branch_number,
                      args.stop_n)
        else:
            run_cycle(args.state_file, args.config_file)
    except StateFileExistsError as exc:
        # Not a lineage failure: the existing state file may belong to a
        # healthy running lineage, so it must not go through mark_failed.
        log.error("%s", exc)
        sys.exit(1)
    except Exception as exc:
        log.exception("Cycle failed for state file %s; halting chain.", args.state_file)
        mark_failed(args.state_file, exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
