# ENSO-MCB Automated Cycle: How It Works

This document explains what the automation actually does and why. For how
to operate it (bootstrapping, monitoring, recovering from failures), see
[docs/RUNBOOK.md](docs/RUNBOOK.md). For the original design rationale and
open questions, see
[docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md](docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md).

## The experiment, in plain language

One CESM2-LE ensemble member ("a lineage") is run forward one simulated
year at a time, where a lineage year Y runs from March 1 Y to March 1 Y+1.
At the end of each year, the automation checks whether the central
Pacific (Niño3.4 region) was warm enough over the just-finished DJF season
(December Y, January–February Y+1) to look like an El Niño event, or, for
a La Niña lineage, cool enough to look like a La Niña. Each lineage watches
for one of the two, set by `event` in its config file. If the event is
found, the automation goes back to that case's June 1 Y restart and branches
off a new case with Marine Cloud Brightening (MCB) seeding turned on for
June through February (JJASONDJF, 9 months), ending March 1 Y+1. The
branch then turns seeding off and carries on as the lineage's case for
the normal year-by-year run. This repeats every year through the
configured end year.

Nobody watches a queue or hand-edits a script for this: each PBS job, when
it finishes, submits the next one itself. The chain runs unattended for
the life of the experiment, only stopping to wait for a human when
something actually fails.

## The two-stage cycle

A lineage is always in exactly one of these stages:

- **`RUNNING`** — the case is advancing a full year at a time, March 1 Y
  to March 1 Y+1 (`STOP_N=12`, `STOP_OPTION=nmonths`). At the end of each
  completed year, the automation checks DJF season Y for the lineage's
  event (see below).
- **`MCB_ON`** — a *new branch case*, created off the June 1 Y restart of
  the case that just finished, running June through February (`STOP_N=9`)
  with `MCB_seeding_amt=1`, ending March 1 Y+1. When it finishes, seeding
  is flipped off (`MCB_seeding_amt=0`) in that same branch case and it is
  resubmitted as the lineage's `RUNNING` case for year Y+1.

Two terminal stages end the chain: **`DONE`** (the lineage reached the
configured end year) and **`FAILED`** (something went wrong and needs a
human — see the Runbook).

```mermaid
stateDiagram-v2
    [*] --> RUNNING: bootstrap
    RUNNING --> RUNNING: no DJF event\nresubmit Mar-Mar, STOP_N=12 (year Y+1)
    RUNNING --> MCB_ON: DJF event detected (El Niño or La Niña)\nbranch from Y-06-01, Jun-Feb, seeding on
    RUNNING --> DONE: Y+1 exceeds end_year
    MCB_ON --> RUNNING: flip seeding off\nresubmit Mar-Mar, STOP_N=12 (year Y+1)
    MCB_ON --> DONE: Y+1 exceeds end_year
    RUNNING --> FAILED: any step raises
    MCB_ON --> FAILED: any step raises
    DONE --> [*]
    FAILED --> [*]
```

Branch/case naming is fully mechanical: the branch number always
increments by 1 from the previous case in the lineage, `refcase` is always
the case that just finished, and the branch start date is always `Y-06-01`.
There is no per-cycle human judgment call.

The case in which the event was found is not continued after a branch: it
stops at March 1 Y+1, and its June Y – February Y+1 output is the no-MCB
counterpart of the branch's MCB period.

## The El Niño and La Niña checks

Both checks compute the same anomaly: the DJF-mean (December Y,
January–February Y+1) area-weighted SST over the Niño3.4 box (5°S–5°N,
170°W–120°W) minus a climatological DJF baseline. The three months are
weighted equally on both sides. They differ only in the comparison:

| `event` | Check script | Detected when the anomaly is | Threshold key (default) | Case-name tag |
| --- | --- | --- | --- | --- |
| `el_nino` (default) | `check_warming.py` | at or above the threshold | `warming_threshold_c` (1.0 °C) | `ENSO_JJASONDJF_375cm3` |
| `la_nina` | `check_cooling.py` | at or below the threshold | `cooling_threshold_c` (−1.0 °C) | `LNSO_JJASONDJF_375cm3` |

`EVENTS` in `enso_mcb_config.py` holds this table. Loading a config
rejects an unknown event and a threshold of the wrong sign (a cooling
threshold written as `1.0` would flag almost every season).

- **`build_climatology.py`** builds that baseline on demand: the mean
  Niño3.4 SST over the 30 DJF seasons immediately preceding the season
  being checked (December Y−30 through February Y), from the CESM2-LE
  archive's monthly SST time-series files for the matching ensemble
  member. Results are cached per `(season, forcing_variant, member, year)`
  so a given season is only built once.
  The cache is shared by every lineage started from the same member,
  whichever event it watches for; each build writes its own temporary
  file and renames it into place, so two lineages building the same
  season at once do not interfere.
- **`check_warming.py`** computes season Y's Niño3.4 SST from the
  just-finished run's archived December, January and February history
  files (the top level of POP's 3-D `TEMP`, since the monthly file has no
  2-D `SST`), subtracts the climatology, and compares to the threshold. It
  prints one line of JSON, e.g.
  `{"year": 2054, "anomaly_c": 1.34, "warming": true}`.
  **`check_cooling.py`** does the same with the La Niña comparison and
  prints `"cooling"` instead of `"warming"`. A non-zero exit code means
  the check itself failed (missing/corrupt data); "no event" is a normal,
  successful result, not a failure.

## One orchestrator invocation

Each PBS job in the chain runs the orchestrator exactly once. It performs
exactly one stage transition, then submits the next PBS job (a CESM
segment) and chains a fresh orchestrator job after it — then exits without
polling or waiting.

```mermaid
flowchart TD
    A["PBS job starts\n(orchestrator_wrapper.sh)"] --> B[Read the lineage's state file]
    B --> C{stage is FAILED or DONE?}
    C -- yes --> Z[Nothing to do, exit]
    C -- no --> D{stage == RUNNING?}
    D -- yes --> E["build_climatology.py\n(member LE2-ens.ordinal, year Y)"]
    E --> F["check_warming.py or check_cooling.py\n(the config's event: Niño3.4 anomaly vs. threshold)"]
    F --> G[decide_transition]
    D -- no --> G
    G --> H{action}
    H -- branch_mcb_on --> I["create_branch_case.sh\n(copies the parent's SourceMods,\nbuilds the case in-job)"]
    I --> J[case.submit]
    H -- flip_mcb_off_resubmit --> K["flip_mcb_off + preview_namelists"]
    K --> L[case.submit resubmit]
    H -- resubmit_running --> L
    H -- stop --> M["write stage=DONE, exit"]
    J --> N[parse the st_archive job ID]
    L --> N
    N --> O[write the updated state file]
    O --> P["qsub -W depend=afterok:jobid -N lineage\n-v STATE_FILE,CONFIG_FILE\n(chain the next orchestrator job)"]
    P --> Q[exit — no polling]
```

Before step D, the orchestrator also prunes the archived restart sets
(`archive/<case>/rest/`) of the case whose segment just finished. Every
segment writes a restart set each month (`REST_N=1`, kept by
`DOUT_S_SAVE_INTERIM_RESTART_FILES=TRUE`) so the June 1 branch point
exists; afterwards only the June 1 and March 1 sets, plus the newest one,
are kept. Pruning failures are logged and do not stop the cycle.

The dependency is deliberately on the **archive** (`st_archive`) job, not
the run job: the DJF check reads from the archived output directory,
so the next orchestrator invocation must not start until archiving has
actually finished.

Any exception raised during steps B–P (a failed `xmlchange`, a
`case.submit`/`qsub` rejection, missing SST or history data, a failed
`case.build`) is caught, written to the state file as stage `FAILED` with
a reason, and the chain is *not* continued. Note the order: by step P the
CESM segment is already queued and the state file already advanced, so a
failure at P leaves that segment running with no orchestrator job queued
after it. See the Runbook for the distinct ways a lineage can stop and how
to recover from each.

## Components

| File | Role |
| --- | --- |
| `enso_mcb_orchestrator.py` | The PBS job entry point. `run_cycle()` performs exactly one transition; `bootstrap()` seeds a lineage's first state and segment; `mark_failed()` records terminal failures. |
| `enso_mcb_decision.py` | `decide_transition()` — the branch/state-machine logic itself. A pure function: state + whether the event was detected + end year in, a `Transition` out. No I/O, no CESM calls — this is what the automated tests exercise directly. |
| `enso_mcb_jobs.py` | Every side-effecting operation: `xmlchange` wrappers, `case.submit`/`qsub` calls, invoking `build_climatology.py`, the event's check script and `create_branch_case.sh` as subprocesses, and `submit_orchestrator_self()` (the self-chaining `qsub`). |
| `enso_mcb_state.py` | The `CycleState` dataclass, `Stage` constants, and atomic JSON load/save (write to a temp file, then `os.replace`). |
| `enso_mcb_config.py` / `enso_mcb_config.yaml` | Config validation and the event definitions (`EVENTS`); the YAML is the template for a lineage's config file (event, ensemble member, paths, project, thresholds, end year). |
| `check_warming.py`, `check_cooling.py` | The El Niño and La Niña checks: Niño3.4 SST anomaly vs. a climatology reference, threshold comparison, JSON result. |
| `build_climatology.py` | Builds (and caches) the rolling 30-season DJF Niño3.4 climatology baseline used by both checks. |
| `create_branch_case.sh` | Parameterized (via environment variables) CESM branch-case creator, called programmatically by the orchestrator for every `MCB_ON` branch. Names the case with the event's tag and copies `SourceMods/src.cam` from the parent case, so the MCB region mask set in the lineage's first case carries to every branch. Supports `DRY_RUN=1` to print the commands it would run instead of executing them. |
| `create_controller_case.sh` | Run by hand to create the very *first* case in a lineage, from the lineage's config file, before the orchestrator's `--bootstrap` mode adopts it. Supports `DRY_RUN=1`. |
| `orchestrator_wrapper.sh` | The actual PBS script `qsub` submits: sets `#PBS` resource directives, `cd`s to the repo checkout, and runs `enso_mcb_orchestrator.py` on the job's `STATE_FILE` and `CONFIG_FILE` with the `ENSO_Control` conda interpreter by absolute path (never activated, so CIME keeps the system Python). |

## State file

One JSON file per lineage (e.g. `state/enso_mcb_1051.json`), holding:

```json
{
  "lineage_name": "enso_mcb_1051",
  "case_name": "b.e21.BSSP370smbb.f09_g17.ENSO_JJASONDJF_375cm3.1051.branch.009",
  "stage": "MCB_ON",
  "branch_number": 9,
  "year": 2054,
  "failed_from_stage": null,
  "failure_reason": null
}
```

`failed_from_stage` and `failure_reason` are only populated when
`stage == "FAILED"`; they record which stage the lineage was in and why it
stopped, so an operator knows where to resume from after fixing the
underlying problem.

## Several lineages at once

Each lineage has its own state file and its own config file (copied from
`enso_mcb_config.yaml`; it sets the event, ensemble member, paths and
thresholds). Bootstrap takes both, and every orchestrator job passes both
to the next one (`qsub -v STATE_FILE=…,CONFIG_FILE=…`, the config as an
absolute path), so lineages with different events or members run side by
side from one checkout. Each job is named after its lineage (`qsub -N`),
which is also the name of its log file, `<lineage>.o<jobid>`. A job queued
before `CONFIG_FILE` existed carries only `STATE_FILE` and reads
`enso_mcb_config.yaml`.

An El Niño and a La Niña lineage of the same member get different case
names (`ENSO_…` and `LNSO_…`) and share the baseline cache safely. Two
lineages with the same event *and* the same member would name their cases
identically, so run at most one per event and member.

## Failure and stopping

There are two distinct ways a lineage stops that look different from the
outside:

- The orchestrator's own Python raises — this **is** recorded as
  `FAILED` in the state file, with a reason.
- A submitted CESM run or archive job fails on the HPC system — the
  orchestrator never observes this (it exits right after submitting), so
  the state file keeps showing a normal, non-terminal stage forever, and
  the chain simply goes quiet.

Telling these apart and recovering from each is covered in full in
[docs/RUNBOOK.md](docs/RUNBOOK.md#recovering-from-a-failure).
