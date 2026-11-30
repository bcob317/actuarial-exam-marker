"""Import hand-marked answers from a CSV and a folder of answer files.

    python -m marker.import_marks --csv <path> --answers <folder> --dest public

Every check runs before anything is written. If any check fails, the full list
of problems is printed and nothing is imported.

"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigError, load_config
from .marks import (
    ANSWER_EXTENSIONS,
    SAMPLES_SET,
    answers_dir,
    assign_splits,
    is_remark,
    list_sets,
    marks_dir,
)
from .schema import DataError, DataMode, Question, allowed_marks, is_half_step, load_questions

COLUMNS = ["question_id", "answer_id", "point_id", "marks_awarded", "max_marks", "marker", "comment"]
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


@dataclass
class Row:
    line: int
    question_id: str
    answer_id: str
    point_id: str
    marks_awarded: float
    max_marks: float
    marker: str
    comment: str


@dataclass
class ImportPlan:
    name: str
    entries: list[dict]                 # what gets written to the set file
    files: dict[str, Path]              # answer_id -> source file
    replaces_existing: bool


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def read_rows(csv_path: Path) -> tuple[list[Row], list[str]]:
    errors: list[str] = []
    rows: list[Row] = []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = [h.strip() for h in (reader.fieldnames or [])]
        if header != COLUMNS:
            return [], [f"the header must be exactly: {', '.join(COLUMNS)} (found: {', '.join(header) or 'nothing'})"]
        for line, raw in enumerate(reader, start=2):
            values = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
            if not any(values.values()):
                continue
            problems = [f"{c} is blank" for c in ("question_id", "answer_id", "marks_awarded", "max_marks", "marker") if not values[c]]
            awarded, maximum = _number(values["marks_awarded"]), _number(values["max_marks"])
            if values["marks_awarded"] and awarded is None:
                problems.append(f"marks_awarded {values['marks_awarded']!r} is not a number")
            if values["max_marks"] and maximum is None:
                problems.append(f"max_marks {values['max_marks']!r} is not a number")
            if problems:
                errors.extend(f"row {line}: {p}" for p in problems)
                continue
            rows.append(Row(line, values["question_id"], values["answer_id"], values["point_id"], awarded, maximum, values["marker"], values["comment"]))
    if not rows and not errors:
        errors.append("the CSV has no data rows")
    return rows, errors


def _existing_answer_ids(dest: DataMode, root: Path | None, skip_set: str) -> dict[str, str]:
    """Answer ids already in the destination, mapped to where they came from."""
    taken: dict[str, str] = {}
    for q in load_questions(dest, root):
        for a in q.sample_answers:
            taken[a.answer_id] = f"the sample answers of question {q.question_id}"
    for name in list_sets(dest, root):
        if name == skip_set:
            continue
        data = json.loads((marks_dir(dest, root) / f"{name}.json").read_text(encoding="utf-8"))
        for entry in data["answers"]:
            taken[entry["answer_id"]] = f"set {name!r}"
    return taken


def build_plan(
    csv_path: Path, answers_folder: Path, dest: DataMode, name: str, root: Path | None = None, corrects: str | None = None
) -> tuple[ImportPlan | None, list[str]]:
    """Validate everything. Returns a plan to write, or None with the list of problems.

    With `corrects`, the CSV is a correction round for answers already in that
    set: the answers must all be in it, their files stay where they are, and
    the original marks are left untouched.
    """
    errors: list[str] = []
    corrected_ids: set[str] = set()
    if corrects:
        corrected_path = marks_dir(dest, root) / f"{corrects}.json"
        if not corrected_path.exists():
            return None, [f"there is no set {corrects!r} in data/{dest}/marks to correct"]
        corrected_ids = {e["answer_id"] for e in json.loads(corrected_path.read_text(encoding="utf-8"))["answers"]}
        answers_folder = answers_dir(dest, root)
    if not _NAME.match(name) or name == SAMPLES_SET:
        errors.append(f"set name {name!r} is not usable: use letters, digits, '-' and '_', and not {SAMPLES_SET!r}")
    if not csv_path.is_file():
        return None, errors + [f"CSV file not found: {csv_path}"]
    if not answers_folder.is_dir():
        return None, errors + [f"answers folder not found: {answers_folder}"]

    rows, row_errors = read_rows(csv_path)
    errors.extend(row_errors)
    try:
        questions: dict[str, Question] = {q.question_id: q for q in load_questions(dest, root)}
    except DataError as exc:
        return None, errors + [str(exc)]

    # Answer files present in the folder.
    files: dict[str, Path] = {}
    for path in sorted(answers_folder.iterdir()):
        if path.is_file() and path.suffix in ANSWER_EXTENSIONS:
            if path.stem in files:
                errors.append(f"answer {path.stem!r} has more than one file ({files[path.stem].name} and {path.name})")
            files[path.stem] = path

    # Row-level checks against the marking scheme.
    answer_question: dict[str, str] = {}
    grouped: dict[tuple[str, str], list[Row]] = {}
    for r in rows:
        where = f"row {r.line}"
        question = questions.get(r.question_id)
        if question is None:
            errors.append(f"{where}: question {r.question_id!r} is not in data/{dest}/questions")
            continue
        if answer_question.setdefault(r.answer_id, r.question_id) != r.question_id:
            errors.append(f"{where}: answer {r.answer_id!r} is listed under two questions ({answer_question[r.answer_id]} and {r.question_id})")
        if r.marks_awarded > r.max_marks:
            errors.append(f"{where}: marks_awarded {r.marks_awarded:g} is more than max_marks {r.max_marks:g}")
        if r.marks_awarded < 0 or not is_half_step(r.marks_awarded):
            errors.append(f"{where}: marks_awarded {r.marks_awarded:g} is not a multiple of 0.5")
        if r.point_id:
            point = next((p for p in question.marking_points if p.id == r.point_id), None)
            if point is None:
                errors.append(f"{where}: point {r.point_id!r} is not in the marking scheme of {r.question_id}")
            else:
                if r.max_marks != point.marks:
                    errors.append(f"{where}: max_marks {r.max_marks:g} does not match point {r.point_id}, which is worth {point.marks:g}")
                elif is_half_step(r.marks_awarded) and r.marks_awarded not in allowed_marks(point.marks):
                    errors.append(f"{where}: {r.marks_awarded:g} is not a valid mark for point {r.point_id}")
        elif r.max_marks != question.max_marks:
            errors.append(f"{where}: a total-only row needs max_marks {question.max_marks:g}, the maximum for {r.question_id} (found {r.max_marks:g})")
        grouped.setdefault((r.answer_id, r.marker), []).append(r)

    # Each (answer, marker) is either one total row or one row for every point.
    entries_by_answer: dict[str, dict] = {}
    for (answer_id, marker), group in grouped.items():
        question = questions.get(group[0].question_id)
        if question is None:
            continue
        lines = ", ".join(str(r.line) for r in group)
        totals = [r for r in group if not r.point_id]
        pointed = [r for r in group if r.point_id]
        marking: dict = {"marker": marker}
        if totals and pointed:
            errors.append(f"answer {answer_id!r}, marker {marker!r}: mixes a total-only row with per-point rows (rows {lines})")
            continue
        if len(totals) > 1:
            errors.append(f"answer {answer_id!r}, marker {marker!r}: more than one total-only row (rows {lines})")
            continue
        if totals:
            marking.update(points=None, total=totals[0].marks_awarded, total_comment=totals[0].comment)
        else:
            seen = [r.point_id for r in pointed]
            repeated = sorted({p for p in seen if seen.count(p) > 1})
            missing = [p.id for p in question.marking_points if p.id not in seen]
            if repeated:
                errors.append(f"answer {answer_id!r}, marker {marker!r}: point(s) {', '.join(repeated)} appear more than once")
            if missing:
                errors.append(f"answer {answer_id!r}, marker {marker!r}: no row for point(s) {', '.join(missing)}; give every point a row, with 0 where no mark was earned")
            if repeated or missing:
                continue
            order = [p.id for p in question.marking_points]
            pointed.sort(key=lambda r: order.index(r.point_id) if r.point_id in order else len(order))
            marking.update(
                points={r.point_id: r.marks_awarded for r in pointed},
                total=None,
                comments={r.point_id: r.comment for r in pointed if r.comment},
            )
        entry = entries_by_answer.setdefault(answer_id, {"answer_id": answer_id, "question_id": question.question_id, "markings": []})
        entry["markings"].append(marking)

    # Rows and files must match one to one.
    for answer_id in sorted(set(answer_question) - set(files)):
        errors.append(f"answer {answer_id!r} has marks but no file {answer_id}.md or {answer_id}.txt in {answers_folder}")
    if not corrects:
        for answer_id in sorted(set(files) - set(answer_question)):
            errors.append(f"answer file {files[answer_id].name} has no rows in the CSV")
    for answer_id in sorted(set(answer_question) - corrected_ids) if corrects else []:
        errors.append(f"answer {answer_id!r} is not in set {corrects!r}, so there is nothing to correct")

    # A second-round marker needs a first round to compare with.
    for answer_id, entry in entries_by_answer.items():
        markers = {m["marker"] for m in entry["markings"]}
        for m in sorted(markers):
            if is_remark(m) and m.removesuffix("_r2") not in markers:
                errors.append(f"answer {answer_id!r}: marker {m!r} is a second round, but there are no marks from {m.removesuffix('_r2')!r}")

    # Ids must not collide with answers already in the destination.
    taken = _existing_answer_ids(dest, root, skip_set=name)
    if corrects:
        taken = {a: where for a, where in taken.items() if a not in corrected_ids}
    for answer_id in sorted(set(answer_question) & set(taken)):
        errors.append(f"answer id {answer_id!r} is already used by {taken[answer_id]}")

    if errors:
        return None, errors
    entries = []
    for answer_id in sorted(entries_by_answer):
        entry = entries_by_answer[answer_id]
        entry["file"] = files[answer_id].name
        entry["markings"].sort(key=lambda m: m["marker"])
        entries.append(entry)
    replaces = (marks_dir(dest, root) / f"{name}.json").exists()
    return ImportPlan(name, entries, {e["answer_id"]: files[e["answer_id"]] for e in entries}, replaces), []


def write_plan(
    plan: ImportPlan, dest: DataMode, seed: int, train_fraction: float, root: Path | None = None, corrects: str | None = None
) -> dict[str, str]:
    """Write the answers, the set file and the split assignments. Returns the splits of this set.

    A correction round writes only its own set file. The answers and their
    splits already exist and are not touched.
    """
    if corrects:
        marks_dir(dest, root).mkdir(parents=True, exist_ok=True)
        (marks_dir(dest, root) / f"{plan.name}.json").write_text(
            json.dumps({"set": plan.name, "corrects": corrects, "answers": plan.entries}, indent=2) + "\n", encoding="utf-8"
        )
        splits = assign_splits([], dest, seed, train_fraction, root)
        return {e["answer_id"]: splits[e["answer_id"]] for e in plan.entries}
    target_answers = answers_dir(dest, root)
    target_answers.mkdir(parents=True, exist_ok=True)
    marks_dir(dest, root).mkdir(parents=True, exist_ok=True)
    set_path = marks_dir(dest, root) / f"{plan.name}.json"

    if plan.replaces_existing:  # drop answer files the new version of this set no longer has
        old = json.loads(set_path.read_text(encoding="utf-8"))
        keep = {e["file"] for e in plan.entries}
        for entry in old["answers"]:
            if entry["file"] not in keep:
                (target_answers / entry["file"]).unlink(missing_ok=True)
    for answer_id, source in plan.files.items():
        for ext in ANSWER_EXTENSIONS:  # an answer may have changed extension between imports
            (target_answers / f"{answer_id}{ext}").unlink(missing_ok=True)
        shutil.copyfile(source, target_answers / source.name)

    set_path.write_text(json.dumps({"set": plan.name, "answers": plan.entries}, indent=2) + "\n", encoding="utf-8")
    splits = assign_splits([(e["question_id"], e["answer_id"]) for e in plan.entries], dest, seed, train_fraction, root)
    return {e["answer_id"]: splits[e["answer_id"]] for e in plan.entries}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.import_marks", description="Import hand-marked answers.")
    p.add_argument("--csv", type=Path, required=True, help="CSV in the format of templates/human_marks_template.csv")
    p.add_argument("--answers", type=Path, help="folder of <answer_id>.md or .txt files; default is answers/ next to the CSV")
    p.add_argument("--dest", choices=["local", "public"], required=True, help="which data folder to import into")
    p.add_argument("--name", help="name for the imported set; default is the CSV file name")
    p.add_argument("--corrects", metavar="SET", help="import as a correction round for answers already in SET; the original marks are kept")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)  # for tests: a different repo root
    args = p.parse_args(argv)

    answers_folder = args.answers or args.csv.parent / "answers"
    name = args.name or args.csv.stem
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    plan, errors = build_plan(args.csv, answers_folder, args.dest, name, args.root, args.corrects)
    if plan is None:
        print(f"Import failed: {len(errors)} problem(s) found. Nothing was imported.\n", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    splits = write_plan(plan, args.dest, cfg.split_seed, cfg.train_fraction, args.root, args.corrects)
    markings = [m for e in plan.entries for m in e["markings"]]
    markers = sorted({m["marker"] for m in markings})
    total_only = sum(1 for m in markings if m["points"] is None)
    remarked = sum(1 for e in plan.entries if any(is_remark(m["marker"]) for m in e["markings"]))
    verb = "Replaced" if plan.replaces_existing else "Imported"
    print(f"{verb} set {plan.name!r} into data/{args.dest}: {len(plan.entries)} answer(s) across {len({e['question_id'] for e in plan.entries})} question(s).")
    print(f"Markers: {', '.join(markers)}. Total-only markings: {total_only}. Answers with a second round: {remarked}.")
    print(f"Split: {sum(s == 'train' for s in splits.values())} train, {sum(s == 'test' for s in splits.values())} test (seed {cfg.split_seed}).")
    if args.corrects:
        print(f"This is a correction round for set {args.corrects!r}. The original marks are unchanged.")
    else:
        print(f"Next: python -m marker.compare --marks {plan.name} --data {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
