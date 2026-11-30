"""Write a readable summary of a folder of question files, for review.

    python -m marker.review_doc --dir data/public/review

Writes REVIEW.md in that folder: each question, its maximum and marks
available, and its marking points. It never includes answers.

    python -m marker.review_doc --dir data/public/review --questions-only

Writes QUESTIONS_ONLY.md instead: each scenario, question and maximum, with
no marking points.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .prompts import format_marks
from .schema import DataError, Question, load_question_file


def render_question(q: Question) -> list[str]:
    available = q.marks_available if q.marks_available is not None else sum(p.marks for p in q.marking_points)
    lines = [f"## {q.question_id}: {q.title or '(untitled)'}", ""]
    lines.append(f"**Type:** {q.question_type}. **Maximum:** {format_marks(q.max_marks)}. "
                 f"**Marks available:** {format_marks(available)} across {len(q.marking_points)} points.")
    lines.append("")
    if q.context:
        lines += [f"> {q.context}", ""]
    lines += [f"**{q.question_text}** [{format_marks(q.max_marks)}]", ""]
    for number, p in enumerate(q.marking_points, start=1):
        lines.append(f"{number}. [{format_marks(p.marks)}] {p.description}")
        for alt in p.alternatives:
            lines.append(f"   - Also accept: {alt}")
        numeric = []
        if p.value is not None:
            numeric.append(f"value `{p.value:g}`")
        if p.tolerance is not None:
            numeric.append(f"tolerance `±{p.tolerance:g}`")
        if p.formula:
            numeric.append(f"formula `{p.formula}` (ids are `p1`, `p2`, … in the order listed)")
        if numeric:
            lines.append("   - " + ", ".join(numeric))
    lines.append("")
    return lines


def build_review(questions: list[Question]) -> str:
    total_points = sum(len(q.marking_points) for q in questions)
    half = sum(1 for q in questions for p in q.marking_points if p.marks == 0.5)
    lines = [
        "# Questions for review",
        "",
        f"{len(questions)} question(s), {total_points} marking points, {half} of them worth half a mark. "
        "Answers are not shown here.",
        "",
        "| Id | Type | Maximum | Marks available | Points |",
        "|---|---|---|---|---|",
    ]
    for q in questions:
        available = q.marks_available if q.marks_available is not None else sum(p.marks for p in q.marking_points)
        lines.append(f"| {q.question_id} | {q.question_type} | {format_marks(q.max_marks)} | {format_marks(available)} | {len(q.marking_points)} |")
    lines.append("")
    for q in questions:
        lines += render_question(q)
    return "\n".join(lines).rstrip() + "\n"


def build_questions_only(questions: list[Question]) -> str:
    """The questions as a candidate would see them: scenario, question and maximum. No marking points."""
    lines = ["# Questions", "", f"{len(questions)} question(s). Marking points and answers are not shown here.", ""]
    for q in questions:
        lines += [f"## {q.question_id}: {q.title or '(untitled)'}", ""]
        if q.context:
            lines += [q.context, ""]
        lines += [f"**{q.question_text}** [{format_marks(q.max_marks)}]", ""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.review_doc", description="Write REVIEW.md for a folder of question files.")
    p.add_argument("--dir", type=Path, required=True, help="folder that holds questions/")
    p.add_argument("--questions-only", action="store_true", help="write QUESTIONS_ONLY.md instead: scenario, question and maximum, no marking points")
    args = p.parse_args(argv)
    try:
        questions = [load_question_file(path) for path in sorted((args.dir / "questions").glob("*.json"))]
    except DataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not questions:
        print(f"error: no question files in {args.dir / 'questions'}", file=sys.stderr)
        return 2
    out = args.dir / ("QUESTIONS_ONLY.md" if args.questions_only else "REVIEW.md")
    out.write_text(build_questions_only(questions) if args.questions_only else build_review(questions), encoding="utf-8")
    print(f"Wrote {out} ({len(questions)} question(s)).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
