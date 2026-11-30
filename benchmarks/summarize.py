"""Summarize a published timing run: one table over its repetitions.

    uv run python -m benchmarks.summarize benchmarks/results/2026-11-27-mini

A run folder holds ``rep1``, ``rep2``, ... (each the output of
``python -m benchmarks.run --performance``) and ``host.txt`` (commit, cores, CPU). The
script checks that the repetitions agree on what was measured, then writes ``summary.md``
next to them. The documentation includes that file, so every figure on the page comes from
the raw files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

from . import dataset, performance

SUMMARY = "summary.md"
RESULTS = Path(__file__).parent / "results"


def _host(folder: Path) -> dict:
    fields = {}
    for line in (folder / "host.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("commit="):
            fields["commit"] = line.split("=", 1)[1].strip()
        elif line.startswith("Cpus_allowed_list:"):
            fields["cores"] = line.split(":", 1)[1].strip()
        elif line.startswith("Model name:"):
            fields["cpu"] = line.split(":", 1)[1].strip()
    return fields


def _clock(folder: Path) -> dict:
    """Turbo setting and the highest clock sampled on the run's cores, if recorded."""
    evidence_file = folder / "lane-evidence.json"
    samples_file = folder / "lane-samples.jsonl"
    if not evidence_file.exists() or not samples_file.exists():
        return {}
    evidence = json.loads(evidence_file.read_text(encoding="utf-8"))
    highest = 0
    for line in samples_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            highest = max(highest, *json.loads(line)["freq_khz"].values())
    return {
        "turbo_off": evidence.get("no_turbo") == 1,
        "throttle_ms": evidence.get("throttle_ms"),
        "max_ghz": highest / 1_000_000,
    }


def load(folder: Path) -> dict:
    """Read every repetition and check that they measured the same thing."""
    folder = Path(folder)
    reps = sorted(folder.glob("rep*/results.json"), key=lambda p: int(p.parent.name[3:]))
    if not reps:
        raise SystemExit(f"no rep*/results.json in {folder}")
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in reps]
    host = _host(folder)
    problems = []

    first = runs[0]["environment"]
    for key in ("python", "arcadedb", "audit_ready_memory", "dataset_sha256"):
        if any(run["environment"][key] != first[key] for run in runs):
            problems.append(f"repetitions differ in {key}")
    committed = hashlib.sha256(dataset.DATA_FILE.read_bytes()).hexdigest()
    if first["dataset_sha256"] != committed:
        problems.append("the run used another input than benchmarks/data")
    if any(run["correctness"] != runs[0]["correctness"] for run in runs):
        problems.append("correctness results differ between repetitions")
    for run in runs:
        for row in run["performance"]:
            registered = performance.THRESHOLDS.get(row["events"], {}).get(row["operation"])
            if row["threshold_ms"] != registered:
                problems.append(f"{row['events']} {row['operation']}: limit is not the registered one")
    if problems:
        raise SystemExit("\n".join(problems))

    rows = []
    for index, row in enumerate(runs[0]["performance"]):
        same = [run["performance"][index] for run in runs]
        if any((r["events"], r["operation"]) != (row["events"], row["operation"]) for r in same):
            raise SystemExit("repetitions list the operations in another order")
        p50 = [r["p50_ms"] for r in same]
        p95 = [r["p95_ms"] for r in same]
        rows.append(
            {
                "events": row["events"],
                "operation": row["operation"],
                "samples": row["samples"],
                "p50_median": statistics.median(p50),
                "p95_median": statistics.median(p95),
                "p95_min": min(p95),
                "p95_max": max(p95),
                "limit": row["threshold_ms"],
                "met": sum(bool(r["passed"]) for r in same),
            }
        )
    checks = runs[0]["correctness"]
    return {
        "runs": len(runs),
        "measured": [run["environment"]["measured_at"] for run in runs],
        "environment": first,
        "host": host,
        "clock": _clock(folder),
        "checks": len(checks),
        "checks_passed": sum(bool(c["passed"]) for c in checks),
        "rows": rows,
    }


def _ms(value: float) -> str:
    return f"{value:,.2f}"


def render(summary: dict) -> str:
    host, env, clock = summary["host"], summary["environment"], summary["clock"]
    start = datetime.fromisoformat(summary["measured"][0])
    day = f"{start.day} {start:%B %Y}"
    cores = host["cores"].replace(",", " and ")
    met = sum(row["met"] for row in summary["rows"])
    total = summary["runs"] * len(summary["rows"])
    conditions = (
        f"One host, {summary['runs']} repetitions, measured on {day} (UTC): "
        f"{host['cpu']}, pinned to cores {cores}"
    )
    if clock:
        conditions += ", turbo off" if clock["turbo_off"] else ""
        conditions += f" (highest sampled clock {clock['max_ghz']:.1f} GHz)"
        if clock["throttle_ms"] == 0:
            conditions += ", no thermal throttling"
    conditions += (
        f"; commit `{host['commit'][:7]}`, Python {env['python']}, "
        f"ArcadeDB {env['arcadedb']}."
    )
    lines = [
        conditions,
        "",
        f"{met} of {total} limit checks met (each operation and size, in each repetition). "
        f"Correctness: {summary['checks_passed']} of {summary['checks']} checks passed, "
        f"with the same result in all {summary['runs']} repetitions.",
        "",
        "| Events | Operation | Samples per run | Median (ms) | 95th percentile (ms) "
        f"| Range over {summary['runs']} runs (ms) | Limit (ms) | Met |",
        "|---:|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in summary["rows"]:
        lines.append(
            f"| {row['events']:,} | `{row['operation']}` | {row['samples']:,} "
            f"| {_ms(row['p50_median'])} | {_ms(row['p95_median'])} "
            f"| {_ms(row['p95_min'])} to {_ms(row['p95_max'])} | {row['limit']:,} "
            f"| {row['met']} of {summary['runs']} |"
        )
    lines += [
        "",
        f"Median and 95th percentile are the median over the {summary['runs']} runs of each "
        "run's own figure; the range is the lowest and highest 95th percentile of the runs.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--check", action="store_true", help="fail if summary.md is out of date")
    args = parser.parse_args(argv)
    text = render(load(args.folder))
    target = args.folder / SUMMARY
    if args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != text:
            print(f"{target} is out of date: run without --check", file=sys.stderr)
            return 1
        return 0
    target.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
