"""The GitHub release notes are the version's section of the changelog."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "release_notes.py"
sys.path.insert(0, str(SCRIPT.parent))

import release_notes  # noqa: E402

CHANGELOG = """# Changelog

## 0.1.0.post1, 2 December 2026

- A fix.

## 0.1.0, 30 November 2026

### Added

- Something.

## 0.0.9

## 0.0.2, 14 August 2026

- Older.
"""


def test_takes_only_that_versions_section():
    assert release_notes.section(CHANGELOG, "0.1.0") == "### Added\n\n- Something.\n"
    assert release_notes.section(CHANGELOG, "0.1.0.post1") == "- A fix.\n"
    assert release_notes.section(CHANGELOG, "0.0.2") == "- Older.\n"


def test_wrapped_lines_are_joined_and_blocks_kept():
    wrapped = (
        "- one item that goes on\n  to a second line.\n- another.\n\n"
        "A paragraph\nin two lines.\n\n```bash\nuv sync\nuv run pytest\n```\n\n| a |\n| b |"
    )
    assert release_notes.unwrap(wrapped) == (
        "- one item that goes on to a second line.\n- another.\n\n"
        "A paragraph in two lines.\n\n```bash\nuv sync\nuv run pytest\n```\n\n| a |\n| b |"
    )


def test_missing_or_empty_section_is_an_error():
    with pytest.raises(LookupError, match="no section"):
        release_notes.section(CHANGELOG, "0.1")
    with pytest.raises(LookupError, match="empty"):
        release_notes.section(CHANGELOG, "0.0.9")


def test_the_script_fails_for_a_version_not_in_the_changelog():
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "9.9.9"], capture_output=True, text=True
    )
    assert run.returncode != 0 and "no section for 9.9.9" in run.stderr


def test_the_current_changelog_has_the_0_1_0_section():
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "0.1.0"], capture_output=True, text=True, check=True
    )
    assert "Docker image" in run.stdout
