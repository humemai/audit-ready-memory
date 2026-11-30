"""Print one version's section of CHANGELOG.md, for the notes of its GitHub release.

    python scripts/release_notes.py 0.1.0 > notes.md

Exits with an error when the changelog has no section for the version, or an empty one.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
# a line that starts a new Markdown block instead of continuing the one above
BLOCK_START = re.compile(r"\s*([-*+] |\d+\. |#|\||```|>)")


def unwrap(text: str) -> str:
    """Join hard-wrapped lines. GitHub shows every line break in a release body as a break."""
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append(line)
            continue
        joinable = (
            not fenced
            and out
            and out[-1].strip()
            and line.strip()
            and not BLOCK_START.match(line)
            and not out[-1].lstrip().startswith(("#", "|", "```"))
        )
        if joinable:
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
    return "\n".join(out)


def section(changelog: str, version: str) -> str:
    """The text under ``## <version>, <date>``, up to the next version's heading."""
    heading = re.compile(rf"## {re.escape(version)}(,|\s*$)")
    lines: list[str] = []
    found = False
    for line in changelog.splitlines():
        if line.startswith("## "):
            if found:
                break
            found = heading.match(line) is not None
        elif found:
            lines.append(line)
    if not found:
        raise LookupError(f"CHANGELOG.md has no section for {version}")
    body = "\n".join(lines).strip()
    if not body:
        raise LookupError(f"the CHANGELOG.md section for {version} is empty")
    return unwrap(body) + "\n"


def main(argv: list[str]) -> None:
    if len(argv) != 1:
        sys.exit("usage: python scripts/release_notes.py <version>")
    try:
        sys.stdout.write(section(CHANGELOG.read_text(encoding="utf-8"), argv[0]))
    except LookupError as reason:
        sys.exit(str(reason))


if __name__ == "__main__":
    main(sys.argv[1:])
