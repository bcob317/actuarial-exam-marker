"""Pre-fill a marks sheet: one row per marking point, every mark at 0.

    python -m marker.prefill_marks --question Q1 --answers a1 a2 a3 --out my_marks.csv
    python -m marker.prefill_marks --question Q2 --answers b1 b2 --out my_marks.csv --append
    python -m marker.prefill_marks --pairs pairs.csv --out my_marks.csv

Edit only the points you award, then import the sheet with marker.import_marks.
The sheet holds ids and numbers only, never the text of a marking scheme.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from .import_marks import COLUMNS
from .prompts import format_marks
from .schema import DataError, DataMode, load_question_file, load_questions


class PrefillError(ValueError):
    pass


def read_pairs(path: Path) -> list[tuple[str, str]]:
    """Read `question_id,answer_id` lines. A header line and blank lines are skipped."""
    pairs = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for line, row in enumerate(csv.reader(f), start=1):
            cells = [c.strip() for c in row]
            if not any(cells) or cells[:2] == ["question_id", "answer_id"]:
                continue
            if len(cells) < 2 or not cells[0] or not cells[1]:
                raise PrefillError(f"{path.name} line {line}: expected question_id,answer_id")
            pairs.append((cells[0], cells[1]))
    return pairs


def build_rows(
    pairs: list[tuple[str, str]], marker: str, mode: DataMode, root: Path | None = None, questions_dir: Path | None = None
) -> list[dict]:
    """One row per marking point for each (question, answer), all at 0.

    The schemes come from data/<mode>/questions, or from `questions_dir` when
    the questions are still drafts somewhere else.
    """
    if questions_dir is not None:
        loaded = [load_question_file(p) for p in sorted(questions_dir.glob("*.json"))]
        where = str(questions_dir)
    else:
        loaded = load_questions(mode, root)
        where = f"data/{mode}/questions"
    questions = {q.question_id: q for q in loaded}
    problems = sorted({f"question {q!r} is not in {where}" for q, _ in pairs if q not in questions})
    seen: dict[str, str] = {}
    for question_id, answer_id in pairs:
        if seen.setdefault(answer_id, question_id) != question_id:
            problems.append(f"answer {answer_id!r} is listed under two questions ({seen[answer_id]} and {question_id})")
    if len(set(pairs)) != len(pairs):
        problems.append("the same answer is listed more than once")
    if problems:
        raise PrefillError("; ".join(problems))
    return [
        {
            "question_id": question_id,
            "answer_id": answer_id,
            "point_id": point.id,
            "marks_awarded": "0",
            "max_marks": format_marks(point.marks),
            "marker": marker,
            "comment": "",
        }
        for question_id, answer_id in pairs
        for point in questions[question_id].marking_points
    ]


def write_sheet(rows: list[dict], out: Path, append: bool = False) -> int:
    """Write the rows, or add them to an existing sheet. Returns the number of rows written."""
    if out.exists() and not append:
        raise PrefillError(f"{out} already exists. Use --append to add to it, or choose another file.")
    existing: set[tuple[str, str]] = set()
    if out.exists():
        with open(out, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if [h.strip() for h in (reader.fieldnames or [])] != COLUMNS:
                raise PrefillError(f"{out} does not have the marks sheet columns, so it cannot be appended to")
            existing = {(r["answer_id"].strip(), r["marker"].strip()) for r in reader}
        clash = sorted({r["answer_id"] for r in rows if (r["answer_id"], r["marker"]) in existing})
        if clash:
            raise PrefillError(f"{out} already has rows from this marker for: {', '.join(clash)}")
    new_file = not out.exists()
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.prefill_marks", description="Pre-fill a marks sheet with every point at 0.")
    p.add_argument("--question", help="question id that the --answers belong to")
    p.add_argument("--answers", nargs="+", metavar="ANSWER_ID", help="answer ids to add rows for")
    p.add_argument("--pairs", type=Path, help="a file of question_id,answer_id lines, for several questions at once")
    p.add_argument("--out", type=Path, required=True, help="the CSV to write")
    p.add_argument("--append", action="store_true", help="add to an existing sheet instead of refusing to overwrite it")
    p.add_argument("--marker", default="ben", help="marker name for the rows; use ben_r2 for a second round (default: ben)")
    p.add_argument("--data", choices=["public", "local"], default="local", help="which data folder holds the marking schemes")
    p.add_argument("--questions-dir", type=Path, help="read the schemes from this folder of question files instead, e.g. drafts under review")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    try:
        if args.pairs and (args.question or args.answers):
            raise PrefillError("use either --pairs, or --question with --answers, not both")
        if args.pairs:
            pairs = read_pairs(args.pairs)
        elif args.question and args.answers:
            pairs = [(args.question, a) for a in args.answers]
        else:
            raise PrefillError("give --question with --answers, or --pairs")
        if not pairs:
            raise PrefillError("no answers were listed")
        rows = build_rows(pairs, args.marker, args.data, args.root, args.questions_dir)
        written = write_sheet(rows, args.out, args.append)
    except (PrefillError, DataError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"Wrote {written} row(s) for {len(pairs)} answer(s) to {args.out}, all at 0, marker {args.marker!r}.")
    print(f"Put each answer in {args.out.parent / 'answers'}/<answer_id>.md, edit the marks you award, then run:")
    print(f"  python -m marker.import_marks --csv {args.out} --dest {args.data}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
