"""Retrieval evals and the CI gate.

For each question the eval knows which document answers it. It runs every question through
the three retrievers (vector, keyword, hybrid) and scores:

- hit@1: the top result is from a right document.
- recall@5: a right document is in the top 5.
- MRR@10: the mean of 1 / rank of the first right document (0 if not in the top 10).

It also searches as clients limited to one space and counts any result from another space as a
leak, which must stay at zero. The gate fails if hybrid falls below the thresholds, or any
metric drops more than `max_drop` against the committed baseline.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .db import connect, ingest_dir, migrate
from .search import Mode, search
from .server import Settings

MODES: tuple[Mode, ...] = ("vector", "keyword", "hybrid")
METRICS = ("hit_at_1", "recall_at_5", "mrr_at_10")


@dataclass
class Question:
    q: str
    expect: list[str]


def load_questions(path: Path) -> list[Question]:
    return [Question(q=d["q"], expect=list(d["expect"])) for d in yaml.safe_load(path.read_text())]


def score(ranked: list[str], expect: list[str]) -> dict[str, float]:
    rank = next((i + 1 for i, doc in enumerate(ranked[:10]) if doc in expect), None)
    return {
        "hit_at_1": 1.0 if rank == 1 else 0.0,
        "recall_at_5": 1.0 if rank is not None and rank <= 5 else 0.0,
        "mrr_at_10": 1.0 / rank if rank else 0.0,
    }


def run(conn: Any, settings: Settings, questions: list[Question], spaces: list[str]) -> dict[str, Any]:
    results: dict[str, Any] = {"questions": len(questions), "modes": {}, "per_question": []}
    totals = {m: dict.fromkeys(METRICS, 0.0) for m in MODES}
    for qn in questions:
        row: dict[str, Any] = {"q": qn.q, "expect": qn.expect}
        for mode in MODES:
            hits = search(conn, settings.embedder, qn.q, spaces, limit=10, mode=mode)
            ranked = list(dict.fromkeys(f"{h.space}/{h.path}" for h in hits))
            s = score(ranked, qn.expect)
            for k, v in s.items():
                totals[mode][k] += v
            row[mode] = {"top": ranked[:3], **s}
        results["per_question"].append(row)
    n = max(len(questions), 1)
    results["modes"] = {m: {k: round(v / n, 4) for k, v in t.items()} for m, t in totals.items()}

    leaks = 0
    for space in spaces:
        for qn in questions:
            for h in search(conn, settings.embedder, qn.q, [space], limit=10):
                leaks += h.space != space
    results["leaks"] = leaks
    return results


def gate(report: dict[str, Any], thresholds: dict[str, Any], baseline: dict[str, Any] | None) -> list[str]:
    failures = []
    for metric, minimum in thresholds.get("hybrid", {}).items():
        got = report["modes"]["hybrid"][metric]
        if got < minimum:
            failures.append(f"hybrid {metric} is {got:.3f}, below the {minimum:.2f} threshold")
    if report["leaks"] > thresholds.get("max_leaks", 0):
        failures.append(f"{report['leaks']} results leaked from spaces the client may not read")
    if baseline:
        max_drop = thresholds.get("max_drop", 0.03)
        for metric in METRICS:
            before = baseline["modes"]["hybrid"][metric]
            after = report["modes"]["hybrid"][metric]
            if before - after > max_drop:
                failures.append(
                    f"hybrid {metric} dropped from {before:.3f} to {after:.3f} (more than {max_drop})"
                )
    return failures


def markdown(report: dict[str, Any], failures: list[str], baseline: dict[str, Any] | None) -> str:
    lines = [
        "## Retrieval evals",
        "",
        f"{report['questions']} questions over the sample handbook.",
        "",
        "| Retriever | hit@1 | recall@5 | MRR@10 |",
        "|---|---|---|---|",
    ]
    for mode in MODES:
        m = report["modes"][mode]
        lines.append(f"| {mode} | {m['hit_at_1']:.3f} | {m['recall_at_5']:.3f} | {m['mrr_at_10']:.3f} |")
    if baseline:
        b = baseline["modes"]["hybrid"]
        h = report["modes"]["hybrid"]
        deltas = ", ".join(f"{k} {h[k] - b[k]:+.3f}" for k in METRICS)
        lines += ["", f"Hybrid against the baseline: {deltas}."]
    lines += ["", f"Permission leaks: {report['leaks']}.", ""]
    lines += ["**Gate: passed.**"] if not failures else ["**Gate: failed.**", *[f"- {f}" for f in failures]]
    missed = [r for r in report["per_question"] if r["hybrid"]["recall_at_5"] == 0]
    if missed:
        lines += ["", "Missed by hybrid:", *[f"- {r['q']} (wanted {', '.join(r['expect'])})" for r in missed]]
    return "\n".join(lines) + "\n"


def ingest_sample(conn: Any, settings: Settings, root: Path) -> list[str]:
    migrate(conn, settings.embedder.dim, settings.embedder.name)
    spaces = sorted(p.name for p in root.iterdir() if p.is_dir())
    for space in spaces:
        ingest_dir(conn, root / space, space, settings.embedder)
    return spaces


def run_cli(settings: Settings, args: argparse.Namespace) -> int:
    questions = load_questions(args.questions)
    thresholds = yaml.safe_load(args.thresholds.read_text())
    baseline = json.loads(args.baseline.read_text()) if args.baseline.exists() else None
    with connect(settings.database_url) as conn:
        spaces = ingest_sample(conn, settings, Path("docs/sample"))
        report = run(conn, settings, questions, spaces)
    failures = gate(report, thresholds, None if args.update_baseline else baseline)
    report["gate"] = {"passed": not failures, "failures": failures}
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    md = markdown(report, failures, baseline)
    if args.markdown:
        args.markdown.write_text(md)
    print(md)
    if args.update_baseline:
        args.baseline.write_text(
            json.dumps({"modes": report["modes"], "leaks": report["leaks"]}, indent=2) + "\n"
        )
    return 0 if not failures else 1
