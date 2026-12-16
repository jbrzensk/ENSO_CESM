import json
import logging
import os
import re
import shutil
import subprocess

log = logging.getLogger(__name__)

JOB_ID_RE = re.compile(r"(\d+)(?:\.\S+)?\s*$")
CASEDIR_RE = re.compile(r"^CASEDIR=(.+)$", re.MULTILINE)

# create_branch_case.sh runs with the full ambient environment. It shells out
# to real CESM/CIME tooling (create_newcase, case.setup, case.build), and
# CIME's derecho machine config resolves arbitrary site variables
# ($ENV{SCRATCH}, $ENV{CESMDATAROOT}, ...) plus the compiler/MPI/module
# environment; an allowlist kept failing one missing variable at a time.
# Everything the script itself reads as configuration is set explicitly in
# create_branch_case()'s env dict *after* copying the ambient environment, so
# a stray PROJECT/CASEROOT/SCRATCHROOT in the PBS job environment can never
# override the configured values. The script's only other knob, DRY_RUN, is
# stripped so it can't leak in either.
STRIPPED_ENV_VARS = ("DRY_RUN",)

# The season build_climatology.py averages over; part of the cache key.
CLIMATOLOGY_SEASON = "DJF"

# Characters a PBS job name may not contain; each becomes "_".
JOB_NAME_BAD_CHARS_RE = re.compile(r"[^A-Za-z0-9_.+-]")

# An archived restart set's directory name: YYYY-MM-DD-SSSSS.
RESTART_DIR_RE = re.compile(r"^\d{4}-(\d{2})-(\d{2})-\d{5}$")
# June 1 is the MCB branch point and March 1 ends every segment; no other
# month's restart set is ever read again.
KEPT_RESTART_MONTH_DAYS = {("06", "01"), ("03", "01")}


def _run_checked(cmd, cwd=None, env=None):
    """Run a command, raising a RuntimeError that *includes the captured output*.

    `subprocess.CalledProcessError.__str__()` is only "returned non-zero exit
    status N" — the actual CIME/qsub error text lives in the captured
    stdout/stderr and would otherwise be thrown away.
    """
    try:
        return subprocess.run(
            cmd, cwd=cwd, env=env, capture_output=True, text=True, check=True,
        )
    except subprocess.CalledProcessError as exc:
        where = f" (in {cwd})" if cwd else ""
        stdout = (exc.stdout or "").strip()
        stderr = (exc.stderr or "").strip()
        raise RuntimeError(
            f"Command {' '.join(cmd)}{where} failed with exit status {exc.returncode}\n"
            f"--- stdout ---\n{stdout}\n"
            f"--- stderr ---\n{stderr}"
        ) from exc


def parse_last_job_id(submit_output: str) -> str:
    """Extract the job ID the orchestrator should depend on from case.submit output.

    case.submit prints one line per submitted job (the run job, then the
    short-term archive job). The orchestrator must depend on the *archive*
    job, since the DJF check reads archived output — so prefer the
    `st_archive` job's line when one is present, rather than blindly
    trusting the last line to be the archive job.

    The match is deliberately on `st_archive` (CIME's actual archive job
    name) and not on the bare word "archive": case.submit output also
    contains archive *paths* (`DOUT_S_ROOT` is
    `/glade/derecho/scratch/<user>/archive/b.e21...`), and JOB_ID_RE would
    happily pull a digit fragment such as "21" out of `b.e21.` on such a
    line. A candidate line must both name `st_archive` and yield a job ID;
    otherwise we fall back to the last line, which is correct for
    single-line output and is the pre-existing behaviour. The real CIME
    output format is still unverified against Derecho — see the pre-flight
    checklist in docs/RUNBOOK.md.
    """
    lines = [line for line in submit_output.strip().splitlines() if line.strip()]
    if not lines:
        raise ValueError("case.submit produced no output to parse a job ID from")

    for line in reversed(lines):
        if "st_archive" not in line.lower():
            continue
        match = JOB_ID_RE.search(line)
        if match:
            return match.group(1)

    match = JOB_ID_RE.search(lines[-1])
    if not match:
        raise ValueError(f"could not parse job ID from case.submit output: {lines[-1]!r}")
    return match.group(1)


def submit_case(case_dir: str) -> str:
    result = _run_checked(["./case.submit"], cwd=case_dir)
    return parse_last_job_id(result.stdout)


def set_stop_n(case_dir: str, stop_n: int) -> None:
    _run_checked(["./xmlchange", f"STOP_N={stop_n}"], cwd=case_dir)


def set_continue_run(case_dir: str, continue_run: bool) -> None:
    value = "TRUE" if continue_run else "FALSE"
    _run_checked(["./xmlchange", f"CONTINUE_RUN={value}"], cwd=case_dir)


def configure_case_for_orchestration(case_dir: str) -> None:
    """Force the XML settings this pipeline depends on onto an existing case.

    The bootstrap case is created outside this automation (by the hand-run
    `create_controller_case.sh`, which sets `RESUBMIT=3` and never sets
    `DOUT_S`/`STOP_OPTION`/restart frequency). Left alone, CIME's own
    auto-resubmit would advance the case concurrently with the orchestrator's
    explicit resubmissions — two chains driving one case — and no June 1
    restart file would ever be written for the MCB branch to start from.

    CONTINUE_RUN is deliberately *not* touched here. An adopted case already
    has run history, so it must end up CONTINUE_RUN=TRUE (continue from the
    existing restart); setting it FALSE even transiently would leave the case
    configured to re-initialize and overwrite that history if anything
    between here and the submission failed. `resubmit_case` sets it TRUE
    right before submitting, which is the only value this pipeline ever wants.
    """
    _run_checked(["./xmlchange", "RESUBMIT=0"], cwd=case_dir)
    _run_checked(["./xmlchange", "STOP_OPTION=nmonths"], cwd=case_dir)
    _run_checked(["./xmlchange", "DOUT_S=TRUE"], cwd=case_dir)
    # Monthly restarts: the MCB branch case starts from the June 1 restart of
    # the RUNNING segment, which CIME only writes if asked for explicitly.
    _run_checked(["./xmlchange", "REST_OPTION=nmonths"], cwd=case_dir)
    _run_checked(["./xmlchange", "REST_N=1"], cwd=case_dir)
    # st_archive otherwise keeps only the segment's final restart set and
    # leaves the interim (e.g. June 1) restart directories empty.
    _run_checked(["./xmlchange", "DOUT_S_SAVE_INTERIM_RESTART_FILES=TRUE"], cwd=case_dir)


def resubmit_case(case_dir: str, stop_n: int) -> str:
    set_stop_n(case_dir, stop_n)
    # RESUBMIT=0 means CIME never advances CONTINUE_RUN itself. Without this,
    # every resubmission would re-run the same segment from its start date
    # instead of continuing forward.
    set_continue_run(case_dir, True)
    return submit_case(case_dir)


def prune_restart_dirs(rest_dir: str) -> list:
    """Delete the archived restart sets in `rest_dir` no later cycle needs.

    REST_N=1 archives a restart set (~20 GB) for every month. This keeps
    every June 1 and March 1 set, plus the newest set whatever its date so
    the case can always continue, and deletes the rest. Entries not named
    like a restart set, and symlinks, are never touched. Returns the paths
    deleted; a missing `rest_dir` deletes nothing.
    """
    if not os.path.isdir(rest_dir):
        return []
    restart_dirs = sorted(
        name for name in os.listdir(rest_dir)
        if RESTART_DIR_RE.match(name)
        and os.path.isdir(os.path.join(rest_dir, name))
        and not os.path.islink(os.path.join(rest_dir, name))
    )
    removed = []
    # Zero-padded YYYY-MM-DD names sort by date, so the last one is newest.
    for name in restart_dirs[:-1]:
        if RESTART_DIR_RE.match(name).groups() in KEPT_RESTART_MONTH_DAYS:
            continue
        path = os.path.join(rest_dir, name)
        shutil.rmtree(path)
        log.info("Removed restart set %s", path)
        removed.append(path)
    return removed


def flip_mcb_off(case_dir: str) -> None:
    nl_path = os.path.join(case_dir, "user_nl_cam")
    with open(nl_path) as f:
        lines = f.readlines()
    lines = [line for line in lines if not line.strip().startswith("MCB_seeding_amt")]
    lines.append("MCB_seeding_amt = 0\n")
    with open(nl_path, "w") as f:
        f.writelines(lines)
    _run_checked(["./preview_namelists"], cwd=case_dir)


def build_climatology(python_exe: str, script_path: str, sst_dir: str, member: str,
                       variant: str, year: int, cache_dir: str) -> str:
    """Build (or reuse) this year's rolling climatology file for `member`.

    The climatology only depends on (variant, member, year), never on
    anything that changes cycle to cycle, so a previously-built file for the
    same (variant, member, year) is reused rather than rebuilt. `variant`
    is included in the cache key so two different forcing variants (e.g.
    "smbb" vs "cmip6") for the same member/year never collide on one file.
    The season ("DJF") is in the key too, so June climatologies cached under
    the old June-based check are never picked up as DJF ones.
    """
    output_path = os.path.join(
        cache_dir, f"nino34_climatology_{CLIMATOLOGY_SEASON}_{variant}_{member}_{year}.nc")
    if os.path.exists(output_path):
        return output_path

    os.makedirs(cache_dir, exist_ok=True)
    result = subprocess.run(
        [python_exe, script_path,
         "--sst-dir", sst_dir,
         "--member", member,
         "--forcing-variant", variant,
         "--year", str(year),
         "--output", output_path],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"build_climatology.py failed: {result.stderr.strip()}")
    return output_path


def run_event_check(python_exe: str, script_path: str, history_files: list,
                    climatology_file: str, year: int, threshold: float) -> dict:
    """Run check_warming.py or check_cooling.py; both take the same options
    and print one line of JSON."""
    result = subprocess.run(
        [python_exe, script_path,
         "--history-files", *history_files,
         "--climatology-file", climatology_file,
         "--year", str(year),
         "--threshold", str(threshold)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"{os.path.basename(script_path)} failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def create_branch_case(script_path: str, ens: str, refcase: str, branch_number: int,
                        startdate: str, stop_n: int, mcb_on: bool, caseroot: str,
                        resoln: str, compset: str, project: str,
                        tagdir: str, scratchroot: str, case_tag: str) -> str:
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in STRIPPED_ENV_VARS
    }
    env.update({
        "ENS": ens,
        "REFCASE": refcase,
        "BRANCH_NUMBER": str(branch_number),
        "STARTDATE": startdate,
        "STOP_N": str(stop_n),
        "MCB_ON": "1" if mcb_on else "0",
        "RESOLN": resoln,
        "COMPSET": compset,
        "PROJECT": project,
        "TAGDIR": tagdir,
        "CASEROOT": caseroot,
        "SCRATCHROOT": scratchroot,
        "CASE_TAG": case_tag,
    })
    result = _run_checked(["bash", script_path], env=env)
    match = CASEDIR_RE.search(result.stdout)
    if not match:
        raise ValueError(f"create_branch_case.sh did not report a CASEDIR: {result.stdout!r}")
    return match.group(1)


def orchestrator_job_name(lineage_name: str) -> str:
    """A PBS job name for a lineage's orchestrator jobs: the lineage name,
    with characters PBS rejects replaced and a leading letter guaranteed."""
    name = JOB_NAME_BAD_CHARS_RE.sub("_", lineage_name)
    if not name[:1].isalpha():
        name = "lineage_" + name
    return name[:236]  # PBS Pro's limit


def submit_orchestrator_self(wrapper_script: str, depend_job_id: str, state_file: str,
                              config_file: str, project: str = None, queue: str = None,
                              job_name: str = None) -> str:
    # The next job gets both files through one `qsub -v` list, which PBS
    # splits on commas: a comma in either path would hand the job a truncated
    # path. Several lineages can then run from one checkout, each with its
    # own state file and config file.
    for name, path in (("state file", state_file), ("config file", config_file)):
        if "," in path:
            raise ValueError(
                f"{name} path {path!r} contains a comma, which qsub -v cannot pass")
    cmd = ["qsub", "-W", f"depend=afterok:{depend_job_id}"]
    # -N overrides the wrapper's `#PBS -N enso_mcb_orchestrator`, so each
    # lineage's jobs, and their <name>.o<jobid> logs, carry its own name.
    if job_name:
        cmd += ["-N", orchestrator_job_name(job_name)]
    # -A/-q override the static #PBS lines in orchestrator_wrapper.sh so the
    # account and queue stay tunable from enso_mcb_config.yaml.
    if project:
        cmd += ["-A", project]
    if queue:
        cmd += ["-q", queue]
    cmd += ["-v", f"STATE_FILE={state_file},CONFIG_FILE={config_file}", wrapper_script]
    result = _run_checked(cmd)
    return result.stdout.strip()
