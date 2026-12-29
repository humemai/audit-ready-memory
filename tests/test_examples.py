"""The documented examples run and print what the documentation says they show."""

import subprocess
import sys
from pathlib import Path

from audit_ready_memory import Memory

ROOT = Path(__file__).parent.parent


def _run(name: str) -> str:
    result = subprocess.run(
        [sys.executable, str(ROOT / "examples" / name)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_removal_request():
    out = _run("removal_request.py")
    assert "recalled before the removal: [0, 1]" in out
    assert "recalled after the removal: [1]" in out
    assert "removed by event 3: the resident asked to remove the phone number" in out
    assert "used by contexts: [2]" in out
    assert "context 2, rank 1: matched query terms: pump; deleted: True" in out
    assert "context 2, rank 2: matched query terms: pump; deleted: False" in out
    assert "original still in the log: True" in out


def test_look_back():
    out = _run("look_back.py")
    assert "shown then: ['the repair is planned for Monday']" in out
    assert "expiry recorded as event 3: 1 item" in out
    assert "in memory at the first recall: 2 items" in out
    assert (
        "in memory now: ['the repair is planned for Monday', "
        "'the repair moves to Tuesday']" in out
    )
    assert "times used: [1]" in out


def test_export_holds_no_content():
    out = _run("export_audit_log.py")
    lines = out.strip().splitlines()
    assert lines[0] == "seq,timestamp,kind,session,who,items,reason"
    assert len(lines) == 4
    assert "private detail" not in out
    assert lines[3].endswith(",deletion,,a,0,asked to remove")


def test_verify_script_parses():
    subprocess.run(["bash", "-n", str(ROOT / "scripts" / "verify.sh")], check=True)


def test_install_commands_match_the_examples():
    # Update the release example and its expected event when preparing a new release.
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    latest = next(
        line
        for line in changelog.splitlines()
        if line.startswith("## ") and line[3:4].isdigit() and ".dev" not in line
    )
    release = latest[3:].split(",", 1)[0]

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs/getting-started/installation.md").read_text(encoding="utf-8")
    install = "uv add git+https://github.com/humemai/audit-ready-memory"
    for page, source, kind in [
        (readme, "--branch main", "context"),
        (guide, f"--tag {release}", "recall"),
    ]:
        command = next(line for line in page.splitlines() if line.startswith("uv add "))
        assert command == f"{install} {source}"
        example = _first_python_block(page)
        assert 'memory.recall("pump")' in example
        assert f"# {kind}" in example


def _first_python_block(page):
    return page.split("```python\n", 1)[1].split("```", 1)[0]


def test_readme_records_context_on_disk(tmp_path):
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    subprocess.run(
        [sys.executable, "-c", _first_python_block(readme)],
        cwd=tmp_path,
        check=True,
    )
    with Memory(tmp_path / "memory-db-main") as memory:
        assert [event.kind for event in memory.events()] == ["message", "document", "context"]
