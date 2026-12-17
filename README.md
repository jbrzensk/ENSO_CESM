# ENSO-MCB Automated Cycle

Automation for a CESM2-LE Marine Cloud Brightening (MCB) experiment: it
watches a running ensemble member for a central-Pacific (Niño3.4) event
in DJF and, when detected, automatically goes back to that year's June
restart and branches off a new case with MCB seeding turned on for June
through February (JJASONDJF), then returns to the normal March-to-March
year-by-year run. The event is set per lineage in its config file: an
El Niño (DJF anomaly at or above +1.0 °C) or a La Niña (at or below
−1.0 °C). It runs unattended on the HPC system (Derecho) as a
self-chaining sequence of PBS jobs, until the last lineage year set by
`end_year` in the config file (2060 in `enso_mcb_config.yaml`). Several
lineages, with different events or ensemble members, can run from one
checkout at once.

See [WORKFLOW.md](WORKFLOW.md) for the full explanation of the experiment
cycle, the warming check, and how each piece fits together (with diagrams).

## Repository layout

| File | Purpose |
| --- | --- |
| `enso_mcb_orchestrator.py` | PBS job entry point; drives one state transition per invocation. |
| `enso_mcb_decision.py` | The branch/state-machine decision logic (pure function, fully unit-tested). |
| `enso_mcb_jobs.py` | All side-effecting operations: CIME `xmlchange`/`case.submit`, subprocess calls, self-chaining `qsub`. |
| `enso_mcb_state.py` | Lineage state (`CycleState`, `Stage`) and its JSON persistence. |
| `enso_mcb_config.py`, `enso_mcb_config.yaml` | Config loading/validation, and the template for a lineage's config file (event, ensemble member, paths, thresholds). Run as a script, `enso_mcb_config.py` prints a lineage's first-case settings for `create_controller_case.sh`. |
| `check_warming.py` | The El Niño check: computes the DJF Niño3.4 SST anomaly and flags a season at or above the warming threshold. |
| `check_cooling.py` | The La Niña check: the same anomaly, flagging a season at or below the cooling threshold. The cycle runs it for a lineage whose config sets `event: "la_nina"`. |
| `scan_warming_years.py`, `scan_cooling_years.py` | Hand-run previews of a CESM2-LE member's El Niño and La Niña DJF seasons; they share a baseline cache. |
| `build_climatology.py` | Builds/caches the rolling 30-season DJF Niño3.4 climatology baseline. |
| `create_branch_case.sh` | Parameterized CESM branch-case creator, called by the orchestrator (`DRY_RUN=1` supported). Each branch copies `SourceMods/src.cam` from its parent case. |
| `create_controller_case.sh` | Creates a lineage's first case by hand from its config file: a hybrid start from the lineage's CESM2-LE member, with MCB seeding off (`DRY_RUN=1` supported). |
| `orchestrator_wrapper.sh` | The PBS script actually submitted to the scheduler; runs the orchestrator on the job's `STATE_FILE` and `CONFIG_FILE`. |
| `extract_nino34_plot_data.py` | Run on Derecho: extracts each lineage's monthly Niño3.4 index into small CSV files for plotting. |
| `plots/plot_nino34_branches.m` | Run locally in MATLAB: plots those CSV files, one panel per lineage (see `plots/Example_plot_ENSO.jpeg`). |
| `docs/RUNBOOK.md` | Operator's guide: pre-flight checklist, bootstrapping, monitoring, failure recovery. |
| `docs/superpowers/` | Design specs and implementation plans. The original automation spec describes a June warming check that has since been replaced by the DJF check. |
| `tex/` | LaTeX technical report: rationale, workflow and call graph. Build with `cd tex && latexmk -pdf report.tex`. |
| `tests/` | Pytest suite — decision logic, orchestrator cycles, and shell-script behavior, all without touching PBS or `/glade`. |

## Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest
```

OR 

```bash
ml conda
conda activate ENSO_Control
pytest
```


The test suite runs in seconds: the branch/warming decision logic and the
orchestrator's per-cycle behavior are tested with real CESM/PBS calls
mocked out, and `create_branch_case.sh` has a `DRY_RUN=1` mode so its shell
logic can be exercised without creating or building a real case.


## Setting up a lineage

Each lineage has its own config file and state file. Copy
`enso_mcb_config.yaml` and change the lines that define the lineage:

```yaml
event: "la_nina"                    # or "el_nino"
ens: "1051"
climatology_member_ordinal: "003"   # confirm against the CESM2-LE archive (RUNBOOK)
```

The event picks the check (`check_warming.py` with `warming_threshold_c`,
or `check_cooling.py` with `cooling_threshold_c`) and the case names
(`ENSO_JJASONDJF_375cm3` or `LNSO_JJASONDJF_375cm3`), so El Niño and La Niña
lineages of the same member never collide. Then, from the repo checkout:

1. `bash create_controller_case.sh lnso_mcb_1051.yaml` creates the first
   case, `…LNSO_JJASONDJF_375cm3.1051.branch.000`, with seeding off.
2. Put the lineage's MCB region mask into that case's `SourceMods/src.cam`.
   Every branch copies its parent's SourceMods, so the mask carries down
   the whole lineage.
3. Build and run the case, then bootstrap the lineage with
   `--config-file lnso_mcb_1051.yaml` and its own `--state-file`.

[docs/RUNBOOK.md](docs/RUNBOOK.md#bootstrapping-a-new-lineage) has the
full commands. Every later PBS job gets the same two files (`qsub -v
STATE_FILE=…,CONFIG_FILE=…`) and is named after the lineage, so `qstat`
and the `<lineage>.o<jobid>` logs show which lineage each job belongs to.

## Check for Possible El Nino Years

The scan_warming_years.py script previews a CESM2-LE member's El Nino seasons before you pick a start year. It is run by hand; the automated cycle does not call it.

```bash
python3 scan_warming_years.py \
    --sst-dir /glade/campaign/collections/gdex/data/d651056/CESM2-LE/ocn/proc/tseries/month_1/SST \
    --member LE2-1091.005 --forcing-variant smbb \
    --start-year 2016 --end-year 2060 --threshold 1.0
```

Each output line is one DJF season (December Y to February Y+1), checked exactly as the pipeline's warming check does: the season's Niño3.4 anomaly against the mean of the 30 DJF seasons before it. A line reads `Y (Dec Y-Feb Y+1): anomaly=<value>C`, with `<-- WARMING` added when the anomaly is at or above the threshold, and the results follow as JSON. A season with a missing month is reported as an error, not as a partial mean.

`scan_cooling_years.py` does the same for La Niña: it takes the same options, flags a season with `<-- COOLING` when its anomaly is at or below `--threshold` (default −1.0 °C), and reuses the baselines `scan_warming_years.py` cached.

```bash
python3 scan_cooling_years.py \
    --sst-dir /glade/campaign/collections/gdex/data/d651056/CESM2-LE/ocn/proc/tseries/month_1/SST \
    --member LE2-1091.005 --forcing-variant smbb \
    --start-year 2016 --end-year 2060
```

## Plotting each lineage's Niño3.4 index

`extract_nino34_plot_data.py` collects what `plots/plot_nino34_branches.m`
needs to draw every case of a lineage on one panel, as in
`plots/Example_plot_ENSO.jpeg`. It starts from each lineage's state file
and follows `RUN_REFCASE` in each case's `env_run.xml` back to the
lineage's first case. Every case after the first is an MCB branch, seeded
June through February.

On Derecho, from the repo checkout (no `conda activate`):

```bash
/glade/work/jabrzenski/conda-envs/ENSO_Control/bin/python3 extract_nino34_plot_data.py \
    --state-file state/enso_mcb_1011.json state/enso_mcb_1031.json state/enso_mcb_1051.json \
    --output-dir /glade/derecho/scratch/jabrzenski/nino34_plot_data
```

It writes three small CSV files per lineage. A re-run only reads history
files it has not read before. The index is the monthly Niño3.4 SST anomaly
from a rolling 30-year climatology of the lineage's CESM2-LE member. That is
the DJF check's baseline, so the December–February mean of the plotted
index is the anomaly `check_warming.py` or `check_cooling.py` compared to
the threshold.

Then copy the directory to your computer and plot it in MATLAB:

```bash
rsync -av jabrzenski@derecho.hpc.ucar.edu:/glade/derecho/scratch/jabrzenski/nino34_plot_data/ nino34_plot_data/
```

```matlab
addpath plots
plot_nino34_branches("nino34_plot_data", OutFile="nino34.png")
```

Each case gets its own color, dotted over its MCB period. A band in the
parent case's color marks the DJF season that started each branch
(`Highlight="overlap"` shades the whole June–February parent/branch overlap
instead). See `help plot_nino34_branches` for the other options.

## Status

The cycle has run on Derecho. Lineage `enso_mcb_1091r`, started from
CESM2-LE member `LE2-1091.005`, ran from January 2030 to February 2060 in
twelve cases: an unseeded first case and eleven MCB branches, one for each
warm DJF season between 2031 and 2058 (Figure 5 of the report in `tex/`).

La Niña lineages use the same cycle, with `check_cooling.py` and their own
case names. As of December 2026 none has yet run through the cycle on
Derecho.

The points the test suite cannot reach were confirmed on Derecho, and the
**pre-flight checklist** in
[docs/RUNBOOK.md](docs/RUNBOOK.md#pre-flight-checklist-do-this-once-before-the-first-bootstrap)
records each one with its date: `case.submit`'s job-ID output, POP history
file naming and variables, and `case.build` timing. A model year of this
configuration costs about 3630 PE-hours on Derecho, about 3 h 10 min of
wall time on the default 1152 PEs, so a run job needs
`JOB_WALLCLOCK_TIME=4:00:00` for each model year it runs (see the
runbook's bootstrap step 5). On another system, or
with another compset or resolution, work through the checklist again before
the first bootstrap.

## Further reading

- [WORKFLOW.md](WORKFLOW.md) — how the automation works, with diagrams.
- [docs/RUNBOOK.md](docs/RUNBOOK.md) — how to operate it: bootstrapping a
  lineage, monitoring, and recovering from failures.
- [tex/](tex/) — the technical report: rationale, experiment design,
  software architecture, and how to run and adapt the workflow. Build it
  with `cd tex && latexmk -pdf report.tex`.
- [docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md](docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md) —
  the original design rationale. Its June warming check has since been
  replaced by the DJF check.
