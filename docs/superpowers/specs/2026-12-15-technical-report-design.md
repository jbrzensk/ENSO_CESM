# Technical Report (LaTeX): Design

## Intent

A standalone LaTeX technical report, in a new `tex/` folder, that documents
this repository for **other climate scientists who might reuse the code to
run their own Marine Cloud Brightening (MCB) experiments**. The author will
later cut a paper's methods section out of it by hand, so the report should
be complete, and organized so that sections lift out cleanly.

It explains why the experiment is built the way it is (the rationale), how
the automated cycle works (the workflow), and how every program in the repo
calls the others, including the bash scripts, the CESM/CIME tools and PBS
(`qsub`). It includes a flowchart of those calls.

## Goals

- Explain the scientific rationale: conditional MCB applied to El Niño
  events, paired MCB/no-MCB branches from the same restart, and why the cycle
  has to be automated (events are not known in advance; a branch must restart
  from a June 1 restart written months before the DJF check).
- Describe the model setup: CESM2, `f09_g17`, `BSSP370smbb` (SSP3-7.0 with
  smoothed biomass burning), hybrid start from a CESM2-LE member's restart,
  and MCB switched on and off through the `MCB_seeding_amt` namelist flag.
- Describe the experiment design: lineages, March-to-March lineage years,
  the DJF Niño3.4 check, the June-through-February MCB branch, and how the
  branch becomes the lineage's next case.
- Describe El Niño detection precisely: the Niño3.4 box, area weighting with
  `TAREA`, surface `TEMP` from POP monthly history files, the rolling
  30-season DJF baseline from the CESM2-LE member, the 1.0 °C threshold, and
  POP's end-of-interval time stamps (`time_bound`).
- Describe the software: every file, what it does, and how it is invoked
  (Python import, subprocess, CIME command, PBS job); the state machine; the
  state and config files; PBS self-chaining on the `st_archive` job;
  restart pruning; the two failure signatures (summarized, pointing to
  `docs/RUNBOOK.md`).
- How to run and adapt it: prerequisites, bootstrapping a lineage, and which
  settings and constants to change for a different experiment (season,
  duration, threshold, region, intervention flag).
- Verification: the pytest suite, `DRY_RUN`, and the items confirmed against
  the real system (dates as recorded in `docs/RUNBOOK.md`).
- Supporting tools: `scan_warming_years.py`, `extract_nino34_plot_data.py`,
  `plots/plot_nino34_branches.m`.
- Citations for the model, ensemble, scenario, forcing, ENSO index, MCB
  background and the computing system, each a real publication with a
  verified DOI in the `.bib` file.

## Non-goals

- The MCB perturbation itself (where clouds are seeded, how strongly, what
  the source modifications change). Only the on/off mechanism is described.
- Step-by-step operator procedures: the pre-flight checklist and failure
  recovery stay in `docs/RUNBOOK.md` and are summarized.
- Scientific results or conclusions from the simulations.

## Anti-goals (a failure even if it compiles)

- Any citation or DOI that does not exist, or that does not support the
  sentence citing it.
- Describing the superseded design in
  `docs/superpowers/specs/2026-08-17-enso-mcb-automation-design.md` (June
  check, three stages, calendar-year segments). The report follows the
  current code and `WORKFLOW.md`.
- Any statement about what the code does that is not true of the code at
  the time of writing.

## Constraints

- LaTeX, in `tex/`, building with `latexmk -pdf` on a standard TeX Live
  install (pdfLaTeX, TikZ, natbib); no unusual packages.
- Citations: only DOIs confirmed against Crossref or DataCite. Verified on
  2026-12-15:
  - Danabasoglu et al. 2020, CESM2, `10.1029/2019MS001916`
  - Rodgers et al. 2021, CESM2-LE, `10.5194/esd-12-1393-2021`
  - O'Neill et al. 2016, ScenarioMIP / SSP3-7.0, `10.5194/gmd-9-3461-2016`
  - Fasullo et al. 2022, smoothed biomass burning, `10.1029/2021GL097420`
  - Trenberth 1997, definition of El Niño / Niño3.4,
    `10.1175/1520-0477(1997)078<2771:TDOENO>2.0.CO;2`
  - Capotondi et al. 2020, ENSO in CESM2, `10.1029/2019MS002022`
  - van Oldenborgh et al. 2021, El Niño indices in a warming climate
    (relative baseline), `10.1088/1748-9326/abe9ed`
  - Latham 1990, MCB proposal, `10.1038/347339b0`
  - Latham et al. 2012, MCB review, `10.1098/rsta.2012.0086`
  - Rasch et al. 2009, cloud seeding in a GCM, `10.1088/1748-9326/4/4/045112`
  - Rasch et al. 2024, MCB model intercomparison protocol,
    `10.5194/gmd-17-7963-2024`
  - NCAR CISL 2023, Derecho, `10.5065/qx9a-pg09` (DataCite)
  CESM/CIME/PBS software documentation has no DOI; mention it in text (by
  name or URL), not as a bibliography entry.

## Approaches

- **A. Paper-ready section plus a compile wrapper.** Section text with no
  preamble, ready to `\input` into a journal template. Light on detail by
  design.
- **B. Standalone technical report (chosen).** Full detail; the author cuts
  a methods section from it. Repeats some of `RUNBOOK.md`, which is
  acceptable because the report summarizes rather than reproduces it.
- Dropped: converting the existing Markdown with pandoc. Those files are
  written for the operator, and their Mermaid diagrams do not convert.

The author chose B, because they will cut the methods section themselves.

## Decided by the author

- Standalone report, in `tex/`.
- Audience: climate scientists who may run their own MCB experiment with it.
- Include the bash scripts, CESM/CIME tools and `qsub`, not just Python.
- MCB: describe only the ability to turn the flag on and off.
- Citations must exist and carry a DOI in the `.bib` file.
- Include the real 1091 lineage plot (`results_1091/El-NinoMCB_ens1091_2030-2060.png`)
  as an example of the branching output. It is copied into `tex/figures/`
  so the report builds from `tex/` alone.
- No real names or affiliations: the title page uses placeholder authors
  and institutions.
- Fix the two scripts listed under "Code fixes before the report".

## Builder's calls (made in this design; the author can override)

- **Layout:** `tex/report.tex` (preamble, title, abstract, `\input`s);
  one file per section in `tex/sections/`, so sections can be lifted out;
  TikZ figures in `tex/figures/*.tex`; `tex/references.bib`;
  `tex/.gitignore` for build files. The built PDF is not committed.
- **Class and citations:** `article`, 11 pt, natbib with `plainnat` (prints
  DOIs), `\citep`/`\citet`, so the text moves into AGU/AMS/Copernicus
  templates with little change.
- **Figures (TikZ):**
  1. Program call flowchart for the automated cycle: solid arrows for Python
     imports, dashed for programs and jobs launched (subprocess, CIME, PBS),
     dotted for files read or written; the `qsub -W depend=afterok` loop back
     to `orchestrator_wrapper.sh` drawn explicitly.
  2. Supporting tools flowchart: `create_ENSO_controller_case.sh`,
     `scan_warming_years.py`, `extract_nino34_plot_data.py` → CSV →
     `plot_nino34_branches.m`.
  3. Timeline of one branching cycle: parent segment March Y to March Y+1,
     DJF check at March 1 Y+1, branch from the June 1 Y restart, MCB June to
     February, then seeding off and the branch carries on.
  4. State diagram: RUNNING, MCB_ON, DONE, FAILED.

  Plus the real 1091 plot (above) as a fifth figure, in "Analysis and
  supporting tools", with a caption explaining colors, dotted MCB periods
  and DJF bands.
- **Outline:** 1 Introduction and motivation; 2 Model and simulation setup;
  3 Experiment design; 4 El Niño detection; 5 Software architecture
  (components table, call flowchart, one orchestrator invocation, state
  machine, state and configuration files, PBS chaining, restart management,
  failure handling); 6 Running an experiment; 7 Adapting the workflow;
  8 Verification and testing; 9 Analysis and supporting tools;
  10 Limitations and caveats; appendices: file inventory, configuration
  reference, example commands.
- **Points the report states plainly**, because a reader reusing the design
  needs them:
  - The trigger uses hindsight: the branch restarts from June 1 Y because
    the unperturbed run's DJF Y turned out warm. It is not a forecast-based
    intervention.
  - The no-MCB counterpart of each branch exists only for June Y to
    February Y+1 (the parent stops at March 1 Y+1). After that the lineage
    continues from the MCB branch, so later years carry the effects of
    earlier interventions.
  - The baseline is a trailing 30-season mean from the CESM2-LE member, not
    from the perturbed run. Under SSP3-7.0 warming a trailing baseline lags
    the forced trend, which biases anomalies warm.
- **Author block:** placeholders ("Author One", "Author Two"; "Institution
  One", "Institution Two"), as the author asked.
- **Code availability:** a short statement pointing to
  `https://github.com/jbrzensk/ENSO_CESM`, the repository's remote.
- **README:** add one row for `tex/` and the build command.

## Code fixes before the report

The report describes the code as it will be after these, so they come
first, as separate changes:

- `create_ENSO_controller_case.sh` writes `MCB_seeding_amt = 0` for a
  lineage's first case, so it starts unseeded (author's decision,
  2026-12-15). It currently writes 1.
- `scan_warming_years.py` defines El Niño exactly as the pipeline does: the
  DJF season (December Y, January–February Y+1) Niño3.4 anomaly against the
  same rolling 30-season DJF baseline, warming when ≥ 1.0 °C (author's
  decision, 2026-12-15). Today it compares June SST against the DJF baseline
  that `build_climatology.py` has built since commit `e69116a`, which flags
  28 of 29 years (2030–2058) in the real 1091 member, against 11 by the
  pipeline's own check. The fix:
  - reuses `build_climatology.py` and `check_warming.py` for the DJF SST
    and baseline, so the two cannot drift apart again;
  - puts the season in its cache file names, so climatology files cached
    by the old June version are never reused;
  - adds tests (it has none), including one showing its anomaly equals
    `check_warming.py`'s for the same season;
  - replaces the README's example output, produced under the old June
    check, with a note to regenerate it.

  It is a hand-run preview tool: nothing in the automated loop calls it, so
  no branching decision in the real runs was affected.
