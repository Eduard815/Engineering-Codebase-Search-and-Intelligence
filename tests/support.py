import os
from pathlib import Path

TESTS = Path(__file__).parent
SAMPLE_REPO = TESTS / "fixtures" / "sample_repo"
SNAPSHOTS = TESTS / "snapshots"


def assert_matches_snapshot(name: str, actual: str) -> None:
    """Compare against tests/snapshots/<name>. Set UPDATE_SNAPSHOTS=1 to rewrite it."""
    path = SNAPSHOTS / name
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8", newline="\n")
        return
    assert path.exists(), f"missing snapshot {path}; run with UPDATE_SNAPSHOTS=1 to create it"
    assert actual == path.read_text(encoding="utf-8")
