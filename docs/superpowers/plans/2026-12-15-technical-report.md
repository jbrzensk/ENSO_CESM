# Technical Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the two scripts the design names, then write a standalone LaTeX technical report in `tex/` that documents this repository for climate scientists who may reuse it.

**Architecture:** Two small code fixes with pytest tests come first, so the report describes the fixed code. The report is an `article` document: `tex/report.tex` (preamble, title, abstract) `\input`s one file per section from `tex/sections/` and TikZ figures from `tex/figures/`; citations come from `tex/references.bib` through natbib.

**Tech Stack:** Python 3 / pytest / xarray (fixes); bash; pdfLaTeX, latexmk, TikZ, natbib + BibTeX (`plainnat`).

**Spec:** `docs/superpowers/specs/2026-12-15-technical-report-design.md`

## Global Constraints

- LaTeX, in `tex/`, building with `latexmk -pdf` on a standard TeX Live install (pdfLaTeX, TikZ, natbib); no unusual packages.
- Citations: only DOIs confirmed against Crossref or DataCite — exactly the 12 listed in the spec's Constraints.
- CESM/CIME/PBS software documentation has no DOI; mention it in text (by name or URL), not as a bibliography entry.
- The report follows the current code and `WORKFLOW.md`, never the superseded `docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md` (June check, three stages, calendar-year segments).
- No statement about what the code does that is not true of the code.
- MCB: describe only the on/off mechanism (`MCB_seeding_amt`), not the perturbation.
- No real names or affiliations: placeholder authors ("Author One", "Author Two") and institutions ("Institution One", "Institution Two").
- The built PDF is not committed.
- Section files contain no `\newcommand`; they use only commands from the preamble's standard packages, so sections can be lifted into another template.

## Review Focus

- A DJF season whose December and January–February sit in different tseries files (e.g. Dec 2024 in `…201501-202412.nc`, Jan–Feb 2025 in `…202501-203412.nc`): the scan must combine both files, not report the season missing. → Task 2, `test_scan_combines_a_season_split_across_files`.
- The last season of the data, whose January–February are not there yet: the scan reports an error for that season, never a one-month "DJF" mean. → Task 2, `test_scan_reports_a_season_with_missing_months`.
- Climatology files cached by the old June version in the default temp cache folder: never reused. → Task 2, `test_scan_ignores_climatology_cached_by_the_june_version`.
- Building the report from `tex/` alone (a clean copy, no `results_1091/`): it must still build, the figure PNG included. → Task 5, Step "Build from a clean copy".
- A reader cutting one section into their own paper: no section may depend on a macro defined in `report.tex`. → every LaTeX task's build step greps `tex/sections/` for `\newcommand`.

## Facts the report must state exactly

Every value below is from the code at branch `tech-report`; the report states them as given and cites the file.

| Fact | Value | Source |
|---|---|---|
| Lineage year | March 1 Y → March 1 Y+1, `STOP_N=12`, `STOP_OPTION=nmonths` | `enso_mcb_decision.py` (`SEGMENT_START_MONTH_DAY`, `SEGMENT_MONTHS`) |
| MCB branch | from the Y-06-01 restart, `STOP_N=9` (June–February), `MCB_seeding_amt = 1` | `enso_mcb_decision.py`, `create_branch_case.sh` |
| MCB off | `flip_mcb_off`: drop `MCB_seeding_amt` lines from `user_nl_cam`, append `= 0`, `./preview_namelists` | `enso_mcb_jobs.py` |
| Check | DJF Y = Dec Y, Jan–Feb Y+1, equally weighted; warming if anomaly ≥ `warming_threshold_c` (1.0 °C) | `check_warming.py`, config |
| Niño3.4 box | 5°S–5°N, 190–240°E (170°W–120°W), area-weighted by `TAREA` | `check_warming.py` |
| History SST | top level of 3-D `TEMP` in `<case>.pop.h.YYYY-MM.nc` | `check_warming.py`, RUNBOOK |
| Baseline | mean of the 30 DJF seasons before Y (Dec Y−30 … Feb Y), CESM2-LE member `LE2-{ens}.{ordinal}`, `smbb` variant, months located by `time_bound` start | `build_climatology.py` |
| Restarts | `REST_OPTION=nmonths`, `REST_N=1`, `DOUT_S_SAVE_INTERIM_RESTART_FILES=TRUE`; keep 06-01 and 03-01 sets plus the newest | `enso_mcb_jobs.py` |
| PBS chain | `qsub -W depend=afterok:<st_archive job id>`, `-A <project> -q <orchestrator_queue>` | `enso_mcb_jobs.py` |
| Orchestrator job | `select=1:ncpus=16`, `walltime=00:20:00`; `case.build` measured at 500 s, `GMAKE_J=16` | `orchestrator_wrapper.sh` |
| Branch case run | `JOB_WALLCLOCK_TIME=4:00:00`, `RUN_TYPE=branch`, `GET_REFCASE=FALSE`, restart set copied from `archive/<refcase>/rest/Y-06-01-00000` | `create_branch_case.sh` |
| Case names | `b.e21.<compset>.<resoln>.ENSO_JJASONDJF_375cm3.<ens>.branch.<NNN>` | `create_branch_case.sh` |
| First case | hybrid from `/glade/campaign/cgd/cesm/CESM2-LE/restarts/<member>/rest/<date>`, `RUN_REFDIR=cesm2_init`, start 2030-01-01, `MCB_seeding_amt = 0` (after Task 1) | `create_ENSO_controller_case.sh` |
| Bootstrap | forces `RESUBMIT=0` etc.; `--start-year`/`--stop-n` must end the segment on March 1 of start-year + 1 | `enso_mcb_orchestrator.py`, RUNBOOK |
| Python | `ENSO_Control` conda env run by absolute path, never activated (CESM 2.1.5 CIME needs `imp`, removed in Python 3.12) | `orchestrator_wrapper.sh` |
| Deployment | `f09_g17`, `BSSP370smbb`, `end_year: 2060` | `enso_mcb_config.yaml` |

---

### Task 1: A lineage's first case starts unseeded

**Files:**
- Modify: `create_ENSO_controller_case.sh:123-127`
- Test: `tests/test_create_controller_case.py` (new)

**Interfaces:**
- Produces: the first case's `user_nl_cam` ends with `MCB_seeding_amt = 0`.

The script runs real CIME commands and has no dry-run mode, so the test reads the script text.

- [ ] **Step 1: Write the failing test** `test_first_case_is_created_with_seeding_off`: read `create_ENSO_controller_case.sh`; the text inside the `cat >> user_nl_cam << EOF … EOF` heredoc, stripped, equals `"MCB_seeding_amt = 0"`.
- [ ] **Step 2: Run it** — `.venv/bin/pytest tests/test_create_controller_case.py -v` → FAIL (`'MCB_seeding_amt = 1' != 'MCB_seeding_amt = 0'`).
- [ ] **Step 3: Change line 125 to `MCB_seeding_amt = 0`**, and the two `echo` lines to `"##### setting MCB seeding off in user_nl_cam (the lineage's first case is unseeded) #####"` and `"##### MCB seeding set off #####"`.
- [ ] **Step 4: Run it** → PASS; full suite `.venv/bin/pytest -q` → all pass.
- [ ] **Step 5: Commit** — `git commit -m "Start a lineage's first case with MCB seeding off"`.

### Task 2: `scan_warming_years.py` uses the pipeline's DJF definition

**Files:**
- Modify: `scan_warming_years.py` (docstring, `extract_june_file`, `scan`, argparse help)
- Modify: `README.md:58-96` ("Check for Possible El Nino Years")
- Test: `tests/test_scan_warming_years.py` (new)

**Interfaces:**
- Consumes: `build_climatology.build_climatology`, `find_sst_files`, `nominal_year_month`, `season_months`, `BASELINE_YEARS`; `check_warming.compute_nino34_sst`, `compute_anomaly`, `is_warming`.
- Produces:
  - `extract_djf_file(sst_dir: str, member: str, variant: str, season_year: int, output_path: str) -> None` — replaces `extract_june_file`. Writes the equally weighted mean of the three `season_months(season_year)` SST fields, in the `SST`/`TAREA`/`TLAT`/`TLONG` layout `build_climatology.py` writes. Raises `ValueError` naming the missing months (as `YYYY-MM`) if any of the three is absent, and on a duplicate month.
  - `scan(...)` keeps its signature and result dicts (`year`, `anomaly_c`, `warming` or `year`, `error`); `year` is now the DJF season year.
  - Cache names: `nino34_climatology_DJF_{variant}_{member}_{year}.nc` (the orchestrator's naming) and a temp `actual_DJF_{variant}_{member}_{year}.nc`, removed after use.

Tests use `write_sst_file`, `make_synthetic_sst_file`, `sst_filename` from `tests/test_build_climatology.py` (end-of-interval time stamps with `time_bound`, as in the real archive).

- [ ] **Step 1: Write the failing tests** in `tests/test_scan_warming_years.py`:
  - `test_scan_flags_a_warm_djf_season_not_a_warm_june`: one 2000–2049 file; every month 27.0 except DJF season 2040 at 28.5 and every June at 29.0. `scan(..., 2035, 2045, 1.0, cache)` flags only 2040 (`anomaly_c == approx(1.5)`); every other season has `anomaly_c == approx(0.0)` and `warming is False`.
  - `test_scan_anomaly_matches_check_warming`: month values that differ every month; for season 2040, `scan`'s `anomaly_c` equals `compute_seasonal_nino34_sst` of three POP-style history files holding the same Dec/Jan/Feb values (`make_pop_monthly_history_file` from `tests/test_check_warming.py`, `sst_var="TEMP"`) minus `compute_nino34_sst` of `build_climatology(..., 2040, ...)`'s output, to `abs=1e-3` (scan rounds to 3 decimals).
  - `test_scan_combines_a_season_split_across_files`: files 1990–2024 and 2025–2049 (1990 so season 2024's 30-season baseline exists), every month 27.0 except season 2024 at 28.2 → season 2024 is reported with `anomaly_c == approx(1.2)`, `warming is True`.
  - `test_scan_reports_a_season_with_missing_months`: data ending December 2049 → the 2049 result has an `error` containing `"2050-01"` and no `anomaly_c`.
  - `test_scan_ignores_climatology_cached_by_the_june_version`: a file at the old name `climatology_smbb_{member}_2040.nc` in the cache folder holding SST 0.0 → season 2040's anomaly is unaffected.
- [ ] **Step 2: Run them** — `.venv/bin/pytest tests/test_scan_warming_years.py -v` → all five FAIL (June compared with the DJF baseline; no missing-month error because June exists; old cache name reused).
- [ ] **Step 3: Implement** `extract_djf_file` and update `scan`: build (or reuse) the cache-named DJF climatology, write the DJF field, anomaly = `compute_nino34_sst(actual) − compute_nino34_sst(climatology)`. Module docstring: "Scan a CESM2-LE member's SST archive for DJF Niño3.4 warming seasons", saying it applies exactly the warming check's definition (DJF season Y = Dec Y, Jan–Feb Y+1, anomaly against the 30 preceding DJF seasons, warming ≥ threshold) and that it is a hand-run preview not called by the automated cycle. `--start-year` help: `"first DJF season year to check (needs the BASELINE_YEARS seasons before it)"`. Printed line: `"{year} (Dec {year}-Feb {year+1}): anomaly=…C"` plus `" <-- WARMING"`.
- [ ] **Step 4: Run them** → PASS; full suite → all pass.
- [ ] **Step 5: README** — keep the command; replace the example output block with one sentence: each line is a DJF season (December Y to February Y+1) checked exactly as the pipeline checks it, and example output must be regenerated on Derecho since the earlier example came from the old June comparison.
- [ ] **Step 6: Commit** — `git commit -m "scan_warming_years: use the pipeline's DJF El Nino definition"`.

### Task 3: Report skeleton, bibliography, and the science sections

**Files:**
- Create: `tex/report.tex`, `tex/references.bib`, `tex/.gitignore`
- Create: `tex/sections/introduction.tex`, `model_setup.tex`, `experiment_design.tex`, `detection.tex`
- Create: `tex/figures/timeline.tex`

**Interfaces:**
- Produces:
  - Bib keys: `danabasoglu2020cesm2`, `rodgers2021ubiquity`, `oneill2016scenariomip`, `fasullo2022spurious`, `trenberth1997definition`, `capotondi2020enso`, `vanoldenborgh2021defining`, `latham1990control`, `latham2012marine`, `rasch2009geoengineering`, `rasch2024protocol`, `cisl2023derecho`.
  - Labels: `sec:intro`, `sec:setup`, `sec:design`, `sec:detection`, `fig:timeline`, `eq:anomaly`.
  - `report.tex` already `\input`s the section files Tasks 4–5 create (`architecture`, `running`, `adapting`, `verification`, `tools`, `limitations`, `appendix`), each created now as a one-line placeholder `\section{…}\label{sec:…}` with labels `sec:architecture`, `sec:running`, `sec:adapting`, `sec:verification`, `sec:tools`, `sec:limitations`.

- [ ] **Step 1: Bibliography.** Build each entry from Crossref (`https://api.crossref.org/works/<doi>`) or DataCite (`https://api.datacite.org/dois/10.5065/qx9a-pg09`) metadata: all authors, title, journal, volume, issue, pages or article number, year, `doi`. `cisl2023derecho` is `@misc` with author `{Computational and Information Systems Laboratory}`, title `Derecho: HPE Cray EX Cluster`, publisher `NSF National Center for Atmospheric Research`, year 2023.
- [ ] **Step 2: `report.tex`.** `\documentclass[11pt]{article}`; packages: `geometry`, `graphicx`, `amsmath`, `booktabs`, `tikz` (libraries `arrows.meta, positioning, fit, calc, shapes.geometric`), `natbib` (`authoryear,round`), `hyperref`, `xcolor`, `url`; `\bibliographystyle{plainnat}`. Title: "An automated, event-triggered branching workflow for Marine Cloud Brightening experiments on El Niño in CESM2"; placeholder authors and institutions; an abstract of about 150 words; a "Code availability" paragraph pointing to `https://github.com/jbrzensk/ENSO_CESM`; computing acknowledgment citing `cisl2023derecho`. `tex/.gitignore`: `*.aux *.bbl *.blg *.log *.out *.toc *.fdb_latexmk *.fls *.synctex.gz report.pdf`.
- [ ] **Step 3: Sections 1–4**, each covering what the spec's Goals list for it, with the values in the facts table:
  - Introduction: MCB background (`latham1990control`, `latham2012marine`, `rasch2009geoengineering`, `rasch2024protocol`); conditional MCB on El Niño events; paired branches from one restart; why automation (events not known in advance; June restart written months before the check; the manual cycle it replaced). Points to Figure `fig:timeline`.
  - Model setup: CESM2 (`danabasoglu2020cesm2`), `f09_g17`, `BSSP370smbb` = SSP3-7.0 (`oneill2016scenariomip`) with smoothed biomass burning (`fasullo2022spurious`), hybrid start from a CESM2-LE member (`rodgers2021ubiquity`), CESM 2.1.5 with MCB source modifications switched by `MCB_seeding_amt`; ENSO in CESM2 (`capotondi2020enso`), no claim beyond "documented by".
  - Experiment design: lineage, March–March year, check, branch, MCB off and continue, case naming, linear chain of cases, end year; the hindsight trigger and the June–February-only counterpart stated plainly.
  - Detection: Equation `eq:anomaly` (DJF mean of the box mean minus the 30-season baseline), the box (`trenberth1997definition`), `TEMP` top level, `time_bound`, threshold, caching; why the baseline comes from the CESM2-LE member and trails (cite `vanoldenborgh2021defining` for baselines in a warming climate).
- [ ] **Step 4: `figures/timeline.tex`**: a TikZ time axis from March Y to March Y+2 with month ticks; the parent segment bar (March Y–March Y+1, ending at the DJF check marker on March 1 Y+1); the branch bar from June 1 Y, dotted/hatched June–February "MCB on", then solid "MCB off, continues as the lineage" to March Y+2; DJF Y shaded on both bars. `\label{fig:timeline}` with a caption.
- [ ] **Step 5: Build** — `cd tex && latexmk -pdf -interaction=nonstopmode report.tex` exits 0; `grep -E "undefined|Citation .* undefined|multiply defined" report.log` prints nothing; `grep -rn '\\newcommand' sections/` prints nothing.
- [ ] **Step 6: Check every DOI** in `references.bib` resolves (Crossref, or DataCite for the Derecho DOI) and the returned title matches the entry's.
- [ ] **Step 7: Look at it** — `pdftoppm -png -r 80 report.pdf <scratchpad>/p` and read the pages: the timeline is legible, nothing overflows the margins.
- [ ] **Step 8: Commit** — `git commit -m "Technical report: skeleton, bibliography, science sections"`.

### Task 4: Software architecture section and its two diagrams

**Files:**
- Modify: `tex/sections/architecture.tex` (replace the placeholder)
- Create: `tex/figures/callgraph.tex`, `tex/figures/states.tex`

**Interfaces:**
- Consumes: labels and bib keys from Task 3.
- Produces: labels `fig:callgraph`, `fig:states`, `tab:components`, `sec:pbs`, `sec:failures`.

- [ ] **Step 1: `figures/callgraph.tex`** — TikZ flowchart of one automated cycle. Nodes: `orchestrator_wrapper.sh` (PBS job); `enso_mcb_orchestrator.py`; `enso_mcb_config.py` + `enso_mcb_config.yaml`; `enso_mcb_state.py` + state JSON; `enso_mcb_decision.py`; `enso_mcb_jobs.py`; `build_climatology.py`; `check_warming.py`; `create_branch_case.sh`; CIME tools (`create_newcase`, `xmlchange`, `case.setup`, `preview_namelists`, `case.build`); `case.submit` → CESM run job → `st_archive` job; `qsub -W depend=afterok` back to `orchestrator_wrapper.sh`. Edge styles with a legend: solid = Python import, dashed = launches a program or job, dotted = reads/writes files (CESM2-LE SST tseries, POP history, climatology cache, restart sets, state JSON). Fits one page at `\textwidth`.
- [ ] **Step 2: `figures/states.tex`** — RUNNING, MCB_ON, DONE, FAILED with the transitions in `WORKFLOW.md`'s state diagram, edge labels as there.
- [ ] **Step 3: `sections/architecture.tex`** — subsections: components (`tab:components`: every file in the repo's README layout table plus `create_ENSO_controller_case.sh`, `scan_warming_years.py`, `extract_nino34_plot_data.py`, `plots/plot_nino34_branches.m`, with how each is invoked); the call graph (Figure `fig:callgraph`, walked through in prose); one orchestrator invocation (the steps in `WORKFLOW.md`'s "One orchestrator invocation", including restart pruning first); state machine (Figure `fig:states`); state and configuration files (state JSON example); PBS chaining (`sec:pbs`: afterok on the archive job and why, no polling, resources sized for `case.build`); restart management; failure handling (`sec:failures`: the two signatures, summarized, pointing to `docs/RUNBOOK.md`). Values from the facts table.
- [ ] **Step 4: Build** as Task 3 Step 5; **look at it** as Task 3 Step 7 — every call-graph label readable, no edge crossing a node.
- [ ] **Step 5: Commit** — `git commit -m "Technical report: software architecture and call graph"`.

### Task 5: Remaining sections, results figure, final checks

**Files:**
- Modify: `tex/sections/running.tex`, `adapting.tex`, `verification.tex`, `tools.tex`, `limitations.tex`, `appendix.tex`
- Create: `tex/figures/tools.tex`; copy `results_1091/El-NinoMCB_ens1091_2030-2060.png` → `tex/figures/nino34_1091_2030-2060.png`
- Modify: `README.md` (layout table row for `tex/` and the build command)

**Interfaces:**
- Consumes: labels and bib keys from Tasks 3–4.
- Produces: labels `fig:tools`, `fig:results1091`.

- [ ] **Step 1: Sections:**
  - Running: prerequisites (CESM 2.1.5 with the MCB source modifications, PBS, the Python environment rule), creating the first case with `create_ENSO_controller_case.sh` (unseeded, per Task 1), build and first run, bootstrap with the `--start-year`/`--stop-n` rule, monitoring; pre-flight checks summarized with a pointer to `docs/RUNBOOK.md`.
  - Adapting: what to change for another experiment, by file: `enso_mcb_config.yaml` keys; `enso_mcb_decision.py` constants (`MCB_START_MONTH_DAY`, `MCB_MONTHS`, `SEGMENT_START_MONTH_DAY`, `SEGMENT_MONTHS`); detection region and season (`check_warming.py` box, `build_climatology.py` `DJF_MONTHS`, `orchestrator.history_file_paths`, and the scan tool, which must stay in step); the intervention switch (`create_branch_case.sh` appends the flag, `flip_mcb_off` removes it — any on/off namelist parameter works the same way); Derecho-specific parts (`#PBS` lines, paths, `cesm2_init`).
  - Verification: the pytest suite (count from `.venv/bin/pytest -q` at this commit), what is mocked, `DRY_RUN=1`, and the items confirmed against Derecho with the dates in `docs/RUNBOOK.md`.
  - Tools: `scan_warming_years.py` (as fixed in Task 2), `extract_nino34_plot_data.py` (lineage walk via `RUN_REFCASE`, monthly anomaly against the same-month trailing 30-year mean, whose DJF mean equals the check's anomaly), `plots/plot_nino34_branches.m`; Figure `fig:tools` and Figure `fig:results1091` (caption: lineage 1091, colors per case in branch order, dotted = MCB period, bands = the DJF season that started each branch in the parent's color, dashed = ±1 °C).
  - Limitations: hindsight trigger; counterfactual only June–February, later years cumulative; trailing baseline lags the warming trend and biases anomalies warm; MCB inferred in the plots from the design, not read from output; items `README.md`'s Status section lists as unverified.
  - Appendix: file inventory; configuration reference (every key in `enso_mcb_config.py`'s `REQUIRED_KEYS`, one line each); example commands (bootstrap, resume, queue by hand, extract and plot).
- [ ] **Step 2: `figures/tools.tex`** — `create_ENSO_controller_case.sh` → first case → `--bootstrap`; `scan_warming_years.py` importing `build_climatology.py` and `check_warming.py`; `extract_nino34_plot_data.py` → three CSV files per lineage → (copy) → `plot_nino34_branches.m`; same edge legend as the call graph.
- [ ] **Step 3: Look at the copied PNG** before writing its caption, so the caption describes what is in it.
- [ ] **Step 4: README** — add `| tex/ | LaTeX technical report: rationale, workflow and call graph. Build with cd tex && latexmk -pdf report.tex. |` to the layout table.
- [ ] **Step 5: Build** as Task 3 Step 5; **look at every page** as Task 3 Step 7.
- [ ] **Step 6: Build from a clean copy** — copy only `tex/` to an empty scratch folder and run `latexmk -pdf -interaction=nonstopmode report.tex` there → exits 0 with no undefined references.
- [ ] **Step 7: Fact pass** — for each row of the facts table, find where the report states it and confirm it matches; grep the report for `June` and confirm no sentence describes a June warming check; grep for `\cite` keys and confirm each of the 12 bib entries is cited at least once.
- [ ] **Step 8: Commit** — `git commit -m "Technical report: running, adapting, verification, tools, limitations"`.
