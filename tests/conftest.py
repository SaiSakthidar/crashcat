from pathlib import Path
import pytest

FIXTURES = Path(__file__).parent / "fixtures"
DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="session")
def labelled_text() -> str:
    return (FIXTURES / "labelled-sample.txt").read_text(encoding="utf-8")


def block_for_label(text: str, label: str) -> str:
    """First raw report block carrying the given issue_id label."""
    import re
    for b in re.split(r"(?m)^(?==== report)", text):
        if f"issue_id: {label}\n" in b:
            return b
    raise KeyError(label)
