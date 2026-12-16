#!/usr/bin/env bash
#PBS -N enso_mcb_orchestrator
#PBS -A UCSD0083
#PBS -l select=1:ncpus=16
#PBS -l walltime=00:20:00
#PBS -q main
#PBS -j oe

# ncpus/walltime confirmed against a real timed case.build on Derecho on
# 2026-09-08 (this experiment's compset/resolution, LE2-1091.005 hybrid
# case): 500s wallclock. ncpus=16 matches GMAKE_J=16 (`./xmlquery GMAKE_J`
# in a built case) — CIME's actual build parallelism, independent of
# whatever ncpus a PBS job happens to request; requesting fewer than
# GMAKE_J undersubscribes the build and requesting more doesn't speed it
# up (see the pre-flight checklist in docs/RUNBOOK.md). walltime=20min is
# ~2.4x the measured time, comfortable headroom over the 1.5x minimum.
#
# A typical orchestrator invocation (no branch cycle) takes about a minute
# and only needs one core, but this same job/resource request covers the
# rarer cycle where warming is detected and create_branch_case.sh runs
# ./case.build synchronously inside this job — hence sizing for the build,
# not the common case.
#
# The -N (name), -A (project) and -q (queue) values above are defaults; the
# orchestrator passes `qsub -N <lineage> -A <project> -q <orchestrator_queue>`
# when chaining the next job, from the lineage's state file and config file,
# which overrides these lines. Each lineage's jobs and their logs
# (<lineage>.o<jobid>) therefore carry the lineage's name.

set -euo pipefail

cd "$PBS_O_WORKDIR"

: "${STATE_FILE:?STATE_FILE must be set (pass via qsub -v STATE_FILE=...)}"

# Each lineage's config file (El Nino or La Nina, ensemble member) travels
# with its state file, so several lineages can run from one checkout. Jobs
# queued before CONFIG_FILE existed carry only STATE_FILE and keep reading
# the original config.
CONFIG_FILE="${CONFIG_FILE:-enso_mcb_config.yaml}"

# The pipeline needs xarray/netCDF4/PyYAML, which live in the "ENSO_Control"
# conda environment, not the bare system python3. Run that environment's
# interpreter by absolute path — do NOT `conda activate` it. Activation puts
# the environment's Python 3.12 first on PATH, and every CIME script the
# orchestrator spawns (xmlchange, case.submit, case.build, ...) resolves
# `python` through PATH; CESM 2.1.5's CIME imports `imp`, which 3.12 removed,
# so they all fail with `No module named 'imp'`. Leaving PATH untouched keeps
# CIME on the same system Python it uses when run by hand. Keep this path in
# sync with `python_exe` in enso_mcb_config.yaml.
ENSO_PYTHON="${ENSO_PYTHON:-/glade/work/jabrzenski/conda-envs/ENSO_Control/bin/python3}"
if [ ! -x "$ENSO_PYTHON" ]; then
  echo "ERROR: no ENSO_Control interpreter at $ENSO_PYTHON" >&2
  echo "       Check the environment exists: module load conda && conda env list" >&2
  exit 1
fi

"$ENSO_PYTHON" enso_mcb_orchestrator.py --state-file "$STATE_FILE" --config-file "$CONFIG_FILE"
