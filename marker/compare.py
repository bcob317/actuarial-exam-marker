"""Run the marker on a set of human-marked answers and write a comparison report.

    python -m marker.compare --marks <set>                 a set imported into data/public
    python -m marker.compare --marks samples               the sample answers in the question files

The report goes to results/compare_<set>.md. A report quotes the answers it
compares, so reports for the other data mode go to a gitignored folder.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import REPO_ROOT
from .config import Config, ConfigError, load_config, with_overrides
from .cost import log_run
from .judge import make_judge
from .marks import SAMPLES_SET, MarkedAnswer, assign_splits, load_marked_set, primary_marker, remark_pairs
from .metrics import EvalRecord, human_agreement, summarise, summary_table
from .pipeline import MarkingError, MarkResult, mark_answer
from .prompts import CalibrationExample, format_marks
from .schema import DataError


def report_path(set_name: str, mode: str, root: Path | None = None) -> Path:
    base = (root or REPO_ROOT) / "results"
    return (base / "local" if mode == "local" else base) / f"compare_{set_name}.md"


def calibration_pool(answers: list[MarkedAnswer], marker: str) -> dict[str, list[CalibrationExample]]:
    """Per question, the train-split answers that have per-point marks from the ground-truth marker."""
    pool: dict[str, list[CalibrationExample]] = {}
    for a in sorted(answers, key=lambda a: a.answer_id):
        marking = a.markings.get(marker)
        if a.split == "train" and marking is not None and marking.points is not None:
            pool.setdefault(a.question.question_id, []).append(
                CalibrationExample(a.answer_id, a.text, dict(marking.points), dict(marking.comments))
            )
    return pool


def to_record(answer: MarkedAnswer, marker: str, result: MarkResult) -> EvalRecord:
    marking = answer.markings[marker]
    return EvalRecord(
        answer_id=answer.answer_id,
        question_id=answer.question.question_id,
        question_type=answer.question.question_type,
        max_marks=answer.question.max_marks,
        human_total=marking.total,
        marker_total=result.marks,
        human_points=marking.points,
        marker_points={p.point_id: p.marks for p in result.points},
        run_totals=result.run_totals,
    )


def ceiling_for(answers: list[MarkedAnswer], marker: str) -> dict | None:
    pairs = remark_pairs(answers, marker)
    if not pairs:
        return None
    return human_agreement([(first.total, second.total, first.points, second.points) for _, first, second in pairs])


def _answer_section(answer: MarkedAnswer, marker: str, result: MarkResult) -> list[str]:
    marking = answer.markings[marker]
    q = answer.question
    diff = result.marks - marking.total
    lines = [
        f"### {answer.answer_id} ({q.question_id}, {q.question_type}, {answer.split or 'no split'})",
        "",
        f"Human {format_marks(marking.total)}, marker {format_marks(result.marks)} of {format_marks(q.max_marks)}. "
        f"Difference {diff:+g}. Confidence {result.confidence}"
        + (f", flagged for review: {', '.join(result.review_flags)}." if result.review_flags else "."),
    ]
    if len(result.run_totals) > 1:
        lines.append(f"Run totals: {', '.join(format_marks(t) for t in result.run_totals)}.")
    if result.capped:
        lines.append(f"Capped from {format_marks(result.raw_total)}.")
    if result.examples_used:
        lines.append(f"Calibration examples shown: {', '.join(result.examples_used)}.")
    if marking.total_comment:
        lines.append(f"Human comment: {marking.total_comment}")

    if marking.points is None:
        lines += ["", "The human gave only a total, so there is no point-by-point comparison."]
    else:
        disagreements = [p for p in result.points if p.marks != marking.points[p.point_id]]
        if not disagreements:
            lines += ["", "No disagreement on any point."]
        for p in disagreements:
            point = q.point(p.point_id)
            quotes = "; ".join(f"“{e}”" for e in p.evidence) or "none"
            lines += [
                "",
                f"- **{p.point_id}** (worth {format_marks(point.marks)}): human {format_marks(marking.points[p.point_id])}, marker {format_marks(p.marks)}"
                + (" as follow-through" if p.marks > 0 and p.basis == "follow_through" else ""),
                f"  - Point: {point.description}",
                f"  - Marker's evidence: {quotes}",
                f"  - Marker's reason: {p.reason}",
                f"  - Human comment: {marking.comments.get(p.point_id) or 'none'}",
            ]
    followed = [p.point_id for p in result.points if p.marks > 0 and p.basis == "follow_through"]
    if followed:
        lines += ["", f"Awarded as follow-through from the candidate's own earlier figure: {', '.join(followed)}."]
    for extra in result.extras:
        quotes = "; ".join(f"“{e}”" for e in extra.evidence)
        lines += ["", f"- **Extra credit** ({format_marks(extra.marks)}): {extra.description}", f"  - Evidence: {quotes}", f"  - Reason: {extra.reason}"]
    return lines + [""]


def build_report(
    set_name: str,
    mode: str,
    marker: str,
    cfg: Config,
    rows: list[tuple[MarkedAnswer, MarkResult]],
    failures: list[tuple[str, str]],
    ceiling: dict | None,
) -> str:
    records = [to_record(a, marker, r) for a, r in rows]
    test_records = [rec for (a, _), rec in zip(rows, records) if a.split == "test"]
    cost = sum(r.cost_usd or 0 for _, r in rows)
    judge_name = cfg.model if cfg.kind == "anthropic" else "stub (offline heuristic; these marks are not meaningful)"
    prompt_version = rows[0][1].prompt_version if rows else "n/a"

    out = [
        f"# Marker vs human marks: {set_name}",
        "",
        f"Data: `data/{mode}`. Ground truth: marker `{marker}`. Judge: {judge_name}, effort {cfg.effort}, "
        f"{cfg.samples} run(s) per answer, prompt `{prompt_version}`.",
        f"Features: evidence required {cfg.evidence_required}, extra points {cfg.extra_points}, "
        f"calibration examples {cfg.calibration_examples}. Cost: ${cost:.4f}.",
        "",
        "## Summary",
        "",
        summary_table(summarise(records), ceiling),
        "",
    ]
    if ceiling is None:
        out += [f"No answers have a second round of marks (`{marker}_r2`), so there is no human ceiling to compare with.", ""]
    if cfg.calibration_examples and test_records and len(test_records) < len(records):
        out += [
            "### Test split only",
            "",
            "Calibration examples come from the train split, so the train answers above are not a fair test.",
            "",
            summary_table(summarise(test_records)),
            "",
        ]
    out += ["## All answers", "", "| Answer | Question | Split | Human | Marker | Difference | Confidence | Review |", "|---|---|---|---|---|---|---|---|"]
    for a, r in rows:
        human = a.markings[marker].total
        out.append(
            f"| {a.answer_id} | {a.question.question_id} | {a.split or ''} | {format_marks(human)} | {format_marks(r.marks)} "
            f"| {r.marks - human:+g} | {r.confidence} | {', '.join(r.review_flags)} |"
        )
    if failures:
        out += ["", "## Failed", ""] + [f"- {answer_id}: {error}" for answer_id, error in failures]
    out += ["", "## Answer by answer", ""]
    for a, r in rows:
        out += _answer_section(a, marker, r)
    return "\n".join(out).rstrip() + "\n"


def run_compare(
    set_name: str, mode: str, cfg: Config, marker: str | None = None, root: Path | None = None, log: bool = True
) -> tuple[Path, dict, list[tuple[str, str]]]:
    """Mark every answer in the set and write the report. Returns its path, the summary and any failures."""
    answers = load_marked_set(set_name, mode, root)
    if not answers:
        raise DataError(f"set {set_name!r} has no answers")
    if set_name == SAMPLES_SET:  # sample answers get their split the first time they are compared
        splits = assign_splits([(a.question.question_id, a.answer_id) for a in answers], mode, cfg.split_seed, cfg.train_fraction, root)
        for a in answers:
            a.split = splits[a.answer_id]
    marker = primary_marker(answers, marker)
    answers = [a for a in answers if marker in a.markings]
    pool = calibration_pool(answers, marker) if cfg.calibration_examples else {}

    judge = make_judge(cfg.kind, cfg.model, cfg.effort, cfg.max_tokens)
    rows: list[tuple[MarkedAnswer, MarkResult]] = []
    failures: list[tuple[str, str]] = []
    for a in sorted(answers, key=lambda a: (a.question.question_id, a.answer_id)):
        try:
            result = mark_answer(a.question, a.text, judge, cfg, a.answer_id, pool.get(a.question.question_id))
        except MarkingError as exc:
            failures.append((a.answer_id, str(exc)))
            continue
        rows.append((a, result))
        if log:
            log_run({"data": mode, "set": set_name, **result.log_record()})

    path = report_path(set_name, mode, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_report(set_name, mode, marker, cfg, rows, failures, ceiling_for(answers, marker)), encoding="utf-8")
    return path, summarise([to_record(a, marker, r) for a, r in rows]), failures


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.compare", description="Compare the marker with human marks.")
    p.add_argument("--marks", required=True, help=f"name of an imported set, or {SAMPLES_SET!r}")
    p.add_argument("--data", choices=["public", "local"], default="public")
    p.add_argument("--marker", help="whose marks are the ground truth; needed only when a set has several first-round markers")
    p.add_argument("--judge", choices=["anthropic", "stub"])
    p.add_argument("--model")
    p.add_argument("--samples", type=int)
    p.add_argument("--profile")
    p.add_argument("--calibration-examples", type=int, choices=[0, 1, 2])
    p.add_argument("--extra-points", action="store_true", default=None)
    p.add_argument("--no-log", action="store_true")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    try:
        cfg = load_config(
            profile=args.profile, kind=args.judge, model=args.model, samples=args.samples,
            calibration_examples=args.calibration_examples, extra_points=args.extra_points,
        )
        if cfg.batch:
            print("note: batch submission arrives with the evaluation harness; sending requests directly.", file=sys.stderr)
            cfg = with_overrides(cfg, batch=False)
        if cfg.kind == "anthropic":
            from dotenv import load_dotenv

            load_dotenv(REPO_ROOT / ".env")
        path, summary, failures = run_compare(args.marks, args.data, cfg, args.marker, args.root, log=not args.no_log)
    except (ConfigError, DataError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    from .metrics import fmt

    print(f"Compared {summary['answers']} answer(s), {len(failures)} failed.")
    print(f"Mean absolute error {fmt(summary['mae'])}, bias {fmt(summary['bias'])}, within 1 mark {fmt(summary['within_1'], percent=True)}.")
    try:
        shown = path.relative_to(args.root or REPO_ROOT)
    except ValueError:
        shown = path
    print(f"Report: {shown}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
