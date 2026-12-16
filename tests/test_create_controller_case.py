import pathlib
import re

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "create_ENSO_controller_case.sh"


def test_first_case_is_created_with_seeding_off():
    """A lineage's first case is the unperturbed run, so it must start unseeded.

    The script runs real CIME commands and has no dry-run mode, so this reads
    the text it appends to user_nl_cam.
    """
    text = SCRIPT.read_text()
    match = re.search(r"cat >> user_nl_cam << EOF\n(.*?)\nEOF\n", text, re.DOTALL)
    assert match is not None, "no user_nl_cam heredoc found"
    assert match.group(1).strip() == "MCB_seeding_amt = 0"
