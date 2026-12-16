#!/usr/bin/env bash
# Creates a lineage's first case (branch.000) from its config file: a hybrid
# start from the lineage's CESM2-LE member, SSP3-7.0, with MCB seeding off.
#
#   bash create_controller_case.sh [config-file]   (default: enso_mcb_config.yaml)
#
# Everything comes from the config file:
#   event                            ENSO_JJASONDJF_375cm3 (el_nino) or
#                                    LNSO_JJASONDJF_375cm3 (la_nina) in the case name
#   ens, climatology_member_ordinal  the CESM2-LE member LE2-{ens}.{ordinal}
#   resoln, compset, project, srcdir, tagdir, caseroot, scratchroot
#
# The case is set up but not built. Before building it, put this lineage's
# MCB region mask into the case's SourceMods/src.cam by hand: every MCB branch
# the orchestrator creates copies its SourceMods from the case it branches
# from, so the mask set here carries down the whole lineage. Then run
# ./case.build and bootstrap the lineage (docs/RUNBOOK.md).
#
# Set DRY_RUN=1 to print the commands that would run instead of executing them.
set -euo pipefail

CONFIG_FILE="${1:-enso_mcb_config.yaml}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The config is read with the ENSO_Control environment's interpreter (it has
# PyYAML), run by absolute path and never activated, as in
# orchestrator_wrapper.sh: an activated environment would put its Python 3.12
# first on PATH, and CIME's scripts below would fail with `No module named 'imp'`.
ENSO_PYTHON="${ENSO_PYTHON:-/glade/work/jabrzenski/conda-envs/ENSO_Control/bin/python3}"

# Sets ENS, MEMBER, CASE_TAG, RESOLN, COMPSET, PROJECT, SRCDIR, TAGDIR,
# CASEROOT and SCRATCHROOT, after the checks the orchestrator makes. Two
# steps, so that a config error stops the script here (set -e).
settings="$("$ENSO_PYTHON" "$SCRIPT_DIR/enso_mcb_config.py" --first-case-settings "$CONFIG_FILE")"
eval "$settings"

# branch.000: the very first case in this lineage, so the orchestrator's
# later --branch-number 0 (its default) matches this case's own suffix and
# the first MCB branch it creates becomes branch.001.
runname="b.e21.${COMPSET}.${RESOLN}.${CASE_TAG}.${ENS}.branch.000"

# The CESM2-LE member this lineage starts from, as a hybrid run.
refcase="b.e21.${COMPSET}.${RESOLN}.${MEMBER}"
stopn=2

# Must exactly match a directory under icsdir below (real CESM2-LE archive
# restart dumps are irregularly spaced: quarterly through 2030, then a few
# decadal snapshots, then quarterly again from 2080). Confirmed available for
# LE2-1091.005 (2026-09-08) and LE2-1051.003 (2026-12-16); for another member:
#   ls /glade/campaign/cgd/cesm/CESM2-LE/restarts/<refcase>/rest/
startdate='2030-01-01'
icsdir="/glade/campaign/cgd/cesm/CESM2-LE/restarts/$refcase/rest/${startdate}-00000"

casedir="$CASEROOT/$runname"
rundir="$SCRATCHROOT/$runname/run"

run() {
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "DRYRUN: $*"
  else
    "$@"
  fi
}

echo "##### setting up case $runname from $refcase #####"

##### Create case

echo "##### creating case #####"

if [ -d "$casedir" ]; then
  echo "##### $casedir already exists, skipping create_newcase (delete it first to force a recreate) #####"
else
  (
    if [ "${DRY_RUN:-0}" != "1" ]; then
      cd "$TAGDIR/cime/scripts"
    fi
    run ./create_newcase --case "$casedir" --res "$RESOLN" --compset "$COMPSET" --project "$PROJECT"
  )
fi

echo "##### create_newcase complete #####"

(
  if [ "${DRY_RUN:-0}" != "1" ]; then
    cd "$casedir"
  fi

  ##### Change xml values

  echo "##### changing xml values #####"

  run ./xmlchange JOB_WALLCLOCK_TIME=1:15:00 --subgroup case.run
  run ./xmlchange RUN_TYPE=hybrid
  run ./xmlchange GET_REFCASE=FALSE
  run ./xmlchange RUN_REFCASE="$refcase"
  # "cesm2_init" is the public CESM2-LE archive's standard reference-restart
  # naming convention.
  run ./xmlchange RUN_REFDIR=cesm2_init
  run ./xmlchange RUN_REFDATE="$startdate"
  run ./xmlchange RUN_STARTDATE="$startdate"
  run ./xmlchange DOUT_S_ROOT="$SCRATCHROOT/archive/$runname/"
  run ./xmlchange CIME_OUTPUT_ROOT="$SCRATCHROOT/"
  run ./xmlchange RUNDIR="$rundir/"

  run ./xmlchange PROJECT="$PROJECT"
  run ./xmlchange STOP_N="$stopn"
  run ./xmlchange STOP_OPTION=nmonths
  run ./xmlchange RESUBMIT=3

  echo "##### xmlchange complete #####"

  ##### Copy initial conditions

  echo "##### copying initial conditions #####"

  if [ -d "$rundir" ] && [ -n "$(ls -A "$rundir" 2>/dev/null)" ]; then
    echo "##### $rundir already has files, skipping copy (delete it first to force a recopy) #####"
  else
    run mkdir -p "$rundir"
    run cp "$icsdir"/* "$rundir"/.
  fi

  echo "##### initial conditions copied #####"

  ##### Set up case, copy source mods and namelist

  echo "##### executing case.setup --reset and preview_namelists #####"

  run ./case.setup --reset
  run ./preview_namelists

  echo "##### case.setup --reset and preview_namelists complete #####"

  echo "##### copying source mods #####"
  run cp "$SRCDIR"/* SourceMods/src.cam/.
  echo "##### source mods copied #####"

  echo "##### setting MCB seeding off in user_nl_cam (the lineage's first case is unseeded) #####"
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "DRYRUN: append 'MCB_seeding_amt = 0' to user_nl_cam"
  else
    cat >> user_nl_cam << EOF
MCB_seeding_amt = 0
EOF
  fi
  echo "##### MCB seeding set off #####"
)

echo "##### script finished: set the region mask in $casedir/SourceMods/src.cam, then ./case.build #####"
