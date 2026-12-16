"""Loads and checks a lineage's config file.

Run as a script, it prints the settings create_controller_case.sh needs to
create the lineage's first case, as shell assignments:

    python3 enso_mcb_config.py --first-case-settings lnso_mcb_1051.yaml
"""
import argparse
import dataclasses
import shlex
import sys

import yaml

REQUIRED_KEYS = [
    "ens", "resoln", "compset", "project", "tagdir",
    "caseroot", "scratchroot", "climatology_sst_dir", "climatology_cache_dir",
    "climatology_forcing_variant", "climatology_member_ordinal",
    "build_climatology_script",
    "end_year", "python_exe",
    "create_branch_case_script", "orchestrator_wrapper_script",
    "orchestrator_queue",
]


@dataclasses.dataclass(frozen=True)
class Event:
    """What a lineage watches for in each DJF season, chosen by the config's
    `event` key."""
    script_key: str      # config key naming the check script
    threshold_key: str   # config key holding the threshold, in C
    threshold_sign: int  # +1: threshold must be above zero; -1: below zero
    result_key: str      # the check script's JSON key that is true when detected
    case_tag: str        # the experiment's part of every branch case name


EVENTS = {
    "el_nino": Event(script_key="check_warming_script", threshold_key="warming_threshold_c",
                     threshold_sign=1, result_key="warming",
                     case_tag="ENSO_JJASONDJF_375cm3"),
    "la_nina": Event(script_key="check_cooling_script", threshold_key="cooling_threshold_c",
                     threshold_sign=-1, result_key="cooling",
                     case_tag="LNSO_JJASONDJF_375cm3"),
}

# Configs written before the `event` key existed watched for El Nino.
DEFAULT_EVENT = "el_nino"


def load_config(path: str) -> dict:
    with open(path) as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict):
        raise ValueError(
            f"{path} did not parse to a YAML mapping (got {type(config).__name__}); "
            "an empty or malformed config file is the usual cause"
        )
    event_name = config.setdefault("event", DEFAULT_EVENT)
    if event_name not in EVENTS:
        raise ValueError(
            f"{path}: event must be one of {sorted(EVENTS)}, got {event_name!r}")
    event = EVENTS[event_name]
    required = REQUIRED_KEYS + [event.script_key, event.threshold_key]
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"{path} is missing required keys: {missing}")
    # check_cooling.py flags a season at or below its threshold, so a cooling
    # threshold written as +1.0 would flag nearly every season; the same goes
    # for a negative warming threshold.
    if config[event.threshold_key] * event.threshold_sign <= 0:
        side = "above" if event.threshold_sign > 0 else "below"
        raise ValueError(
            f"{path}: {event.threshold_key} must be {side} zero for event "
            f"{event_name!r}, got {config[event.threshold_key]}")
    return config


def member_name(config: dict) -> str:
    """The lineage's CESM2-LE member, LE2-{ens}.{ordinal}."""
    return f"LE2-{config['ens']}.{config['climatology_member_ordinal']}"


def first_case_settings(config: dict) -> dict:
    """What create_controller_case.sh needs to create the lineage's first
    case. Only that case reads `srcdir`: every MCB branch copies its
    SourceMods from the case it branches from."""
    if "srcdir" not in config:
        raise ValueError(
            "config is missing srcdir, the CAM source modifications copied into "
            "the lineage's first case")
    return {
        "ENS": config["ens"],
        "MEMBER": member_name(config),
        "CASE_TAG": EVENTS[config["event"]].case_tag,
        "RESOLN": config["resoln"],
        "COMPSET": config["compset"],
        "PROJECT": config["project"],
        "SRCDIR": config["srcdir"],
        "TAGDIR": config["tagdir"],
        "CASEROOT": config["caseroot"],
        "SCRATCHROOT": config["scratchroot"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--first-case-settings", metavar="CONFIG_FILE", required=True,
                        help="print the first case's settings from CONFIG_FILE as "
                             "shell assignments")
    args = parser.parse_args()
    try:
        settings = first_case_settings(load_config(args.first_case_settings))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    for name, value in settings.items():
        print(f"{name}={shlex.quote(str(value))}")


if __name__ == "__main__":
    main()
