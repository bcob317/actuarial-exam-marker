"""Import exam papers and their examiners' reports into data/local.

    python -m marker.import_papers                 import every paper in data/local/import_manifest.json
    python -m marker.import_papers --paper-id ID   one paper from the manifest
    python -m marker.import_papers --promote       move held parts that now pass into the question folder

Each part of each question becomes one question file. A part is imported only
when it passes every check. The main check is that the marks of its extracted
marking points add up to the "marks available" the report states. A part that
fails is not imported: it is written to data/local/review/held/ and listed,
with the reason, in data/local/review/import_report.md.

Imported questions have the type "unclassified" until a type is approved (see
marker.draft_types). This command always writes to data/local. It prints ids
and counts only, never question or scheme text.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from .paper_parser import PaperQuestion, ReportPart, parse_question_paper, parse_report
from .schema import Question, data_dir, validation_messages

MODE = "local"
MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
          "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}


class ImportError_(ValueError):
    pass


@dataclass
class PartResult:
    question_id: str
    paper_marks: float | None
    maximum: float | None
    available: float | None
    extracted: float
    points: int
    wrapped_points: int
    reasons: list[str] = field(default_factory=list)   # why it is held; empty when it can be imported
    notes: list[str] = field(default_factory=list)     # worth knowing, but not a reason to hold
    question: dict | None = None
    status: str = ""                                    # imported | held | exists


def manifest_path(root: Path | None = None) -> Path:
    return data_dir(MODE, root) / "import_manifest.json"


def review_dir(root: Path | None = None) -> Path:
    return data_dir(MODE, root) / "review"


def held_dir(root: Path | None = None) -> Path:
    return review_dir(root) / "held"


def report_path(root: Path | None = None) -> Path:
    return review_dir(root) / "import_report.md"


def paper_id(year: int, sitting: str, paper_number: int) -> str:
    month = MONTHS.get(sitting.strip().lower())
    if month is None:
        raise ImportError_(f"sitting must be a month name, got {sitting!r}")
    return f"cp1-{year}-{month:02d}-p{paper_number}"


def part_id(paper: str, question: int, label: str | None) -> str:
    return f"{paper}-q{question:02d}" + (f"-{label.strip('()')}" if label else "")


def _g(value: float | None) -> str:
    return "–" if value is None else f"{value:g}"


def reconcile(paper: str, meta: dict, questions: list[PaperQuestion], report: list[ReportPart]) -> list[PartResult]:
    """Match each part of the paper to its solution and run every check."""
    solutions = {(p.question, p.label): p for p in report}
    results = []
    for q in questions:
        for part in q.parts:
            qid = part_id(paper, q.number, part.label)
            sol = solutions.get((q.number, part.label))
            if sol is None:
                results.append(PartResult(qid, part.marks, None, None, 0.0, 0, 0, ["no solution found in the report"]))
                continue

            available, extracted = sol.marks_available, sol.extracted_total
            r = PartResult(qid, part.marks, sol.maximum, available, extracted, len(sol.points),
                           sum(1 for p in sol.points if p.lines > 1))
            if not sol.points:
                r.reasons.append("no marking points extracted")
            if not sol.closed:
                r.reasons.append("no 'marks available' line for this part")
            elif sol.ambiguous_available:
                figures = ", ".join(_g(a) for a in sol.available)
                r.reasons.append(f"the 'marks available' line gives several figures ({figures})")
            elif available is None:
                r.reasons.append("the 'marks available' line gives no figure")
            elif sol.points and extracted != available:
                r.reasons.append(f"points add up to {_g(extracted)} but marks available is {_g(available)} (difference {extracted - available:+g})")
            if sol.closed and sol.maximum is None:
                r.reasons.append("the 'marks available' line gives no maximum")
            if part.marks is None:
                r.reasons.append("no marks found for this part in the question paper")
            elif sol.maximum is not None and sol.maximum != part.marks:
                r.reasons.append(f"report maximum {_g(sol.maximum)} differs from the paper's {_g(part.marks)} marks")
            if sol.rules:
                r.reasons.append("special marking rule in the scheme: " + "; ".join(f"[{rule}]" for rule in sorted(set(sol.rules))))
            if sol.stray_marks:
                r.reasons.append(f"{sol.stray_marks} mark(s) with no text attached")
            max_marks = sol.maximum if sol.maximum is not None else part.marks
            if sol.points and max_marks is not None and extracted < max_marks:
                r.reasons.append(f"points add up to {_g(extracted)}, less than the maximum {_g(max_marks)}")
            if any(p.marks <= 0 or not float(p.marks * 2).is_integer() for p in sol.points):
                r.reasons.append("a marking point has a mark that is not a positive multiple of ½")

            if sol.dropped_lines:
                r.notes.append(f"{sol.dropped_lines} line(s) of text belonged to no marking point")
            if len(sol.available) > 1 and not sol.ambiguous_available:
                r.notes.append("the 'marks available' figure was repeated on its line")
            if not part.text.strip():
                r.reasons.append("no question text extracted")

            r.question = {
                "schema_version": 1,
                "question_id": qid,
                "title": f"CP1 {meta['sitting']} {meta['year']} Paper {meta['paper_number']} Q{q.number}{part.label or ''}",
                "placeholder": False,
                "question_type": "unclassified",
                "context": q.stem or None,
                "question_text": part.text or "(not extracted)",
                "max_marks": max_marks,
                "marks_available": available,
                "source": {"paper": paper, "question": q.number, "part": part.label, "paper_total": q.total},
                "marking_points": [
                    {"id": f"p{i}", "description": p.text, "marks": p.marks, "alternatives": []}
                    for i, p in enumerate(sol.points, start=1)
                ],
                "sample_answers": [],
            }
            if not r.reasons:
                try:
                    Question.model_validate(r.question)
                except ValidationError as exc:
                    r.reasons.append(f"not a valid question file: {validation_messages(exc)}")
            results.append(r)

    known = {(q.number, p.label) for q in questions for p in q.parts}
    for sol in report:
        if (sol.question, sol.label) not in known:
            results.append(PartResult(part_id(paper, sol.question, sol.label), None, sol.maximum, sol.marks_available,
                                      sol.extracted_total, len(sol.points), 0, ["in the report but not found in the question paper"]))
    return results


def write_results(results: list[PartResult], root: Path | None = None, overwrite: bool = False) -> None:
    """Write passing parts as question files and failing parts as held drafts."""
    questions = data_dir(MODE, root) / "questions"
    questions.mkdir(parents=True, exist_ok=True)
    held_dir(root).mkdir(parents=True, exist_ok=True)
    for r in results:
        target = questions / f"{r.question_id}.json"
        held = held_dir(root) / f"{r.question_id}.json"
        if target.exists() and not overwrite:
            # Never overwrite an imported question: it may carry approved types and numeric fields.
            r.status = "exists"
            continue
        if r.reasons:
            r.status = "held"
            payload = {
                "how_to_fix": (
                    "This part failed a check and was not imported. Correct 'question' against the PDF (for example a "
                    "missing or wrong mark), or set 'accept_as_is' to true if the draft is right and the report's own "
                    "figures are wrong. Then run: python -m marker.import_papers --promote"
                ),
                "reasons": r.reasons,
                "accept_as_is": False,
                "question": r.question,
            }
            held.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            r.status = "imported"
            target.write_text(json.dumps(r.question, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            held.unlink(missing_ok=True)


def build_report(by_paper: dict[str, list[PartResult]]) -> str:
    """The review report: ids and numbers only."""
    every = [r for results in by_paper.values() for r in results]
    count = lambda status: sum(1 for r in every if r.status == status)  # noqa: E731
    lines = [
        "# Import report",
        "",
        f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')}. "
        f"{len(every)} part(s) across {len(by_paper)} paper(s): {count('imported')} imported, "
        f"{count('held')} held for review, {count('exists')} already imported and left alone.",
        "",
        "A held part is in `data/local/review/held/<id>.json`. It is not used for marking until it is fixed and promoted.",
        "",
    ]
    for paper, results in by_paper.items():
        held = [r for r in results if r.status == "held"]
        lines += [
            f"## {paper}",
            "",
            f"{len(results)} part(s): {sum(r.status == 'imported' for r in results)} imported, {len(held)} held, "
            f"{sum(r.status == 'exists' for r in results)} already imported. "
            f"{sum(r.points for r in results)} marking points, {sum(r.wrapped_points for r in results)} of them over more than one line.",
            "",
            "| Part | Status | Paper marks | Maximum | Marks available | Points add up to | Points | Reason held / notes |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in results:
            detail = "; ".join(r.reasons) if r.status == "held" else "; ".join(r.notes)
            lines.append(
                f"| {r.question_id} | {r.status} | {_g(r.paper_marks)} | {_g(r.maximum)} | {_g(r.available)} "
                f"| {_g(r.extracted)} | {r.points} | {detail} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_manifest(root: Path | None = None) -> list[dict]:
    path = manifest_path(root)
    if not path.exists():
        raise ImportError_(f"no manifest at {path}. It lists each paper's two PDFs; see templates/README.md.")
    papers = json.loads(path.read_text(encoding="utf-8")).get("papers", [])
    for entry in papers:
        missing = [k for k in ("year", "sitting", "paper_number", "question_paper", "examiners_report") if k not in entry]
        if missing:
            raise ImportError_(f"a manifest entry is missing: {', '.join(missing)}")
    return papers


def import_paper(entry: dict, root: Path | None = None, overwrite: bool = False, extractor=None) -> tuple[str, list[PartResult]]:
    """Import one paper. `extractor` turns a PDF path into its lines (replaced in tests)."""
    if extractor is None:
        from .pdf_text import extract_pdf, strip_running_lines

        def extractor(path: str) -> list[str]:
            return strip_running_lines(extract_pdf(path).pages)

    paper = paper_id(int(entry["year"]), entry["sitting"], int(entry["paper_number"]))
    questions = parse_question_paper(extractor(entry["question_paper"]))
    if not questions:
        raise ImportError_(f"{paper}: no questions found in the question paper")
    structure = {q.number: [p.label for p in q.parts] for q in questions}
    report = parse_report(extractor(entry["examiners_report"]), structure)
    results = reconcile(paper, entry, questions, report)
    write_results(results, root, overwrite)
    return paper, results


def promote(root: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """Move held parts into the question folder once they pass, or are accepted as they are."""
    promoted: list[str] = []
    still_held: dict[str, str] = {}
    questions = data_dir(MODE, root) / "questions"
    questions.mkdir(parents=True, exist_ok=True)
    for path in sorted(held_dir(root).glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        draft = payload.get("question")
        if not draft:
            still_held[path.stem] = "there is no draft question to promote"
            continue
        try:
            question = Question.model_validate(draft)
        except ValidationError as exc:
            still_held[path.stem] = f"not a valid question file: {validation_messages(exc)}"
            continue
        total = sum(p.marks for p in question.marking_points)
        reconciles = question.marks_available is not None and total == question.marks_available
        if not reconciles and payload.get("accept_as_is") is not True:
            still_held[path.stem] = (
                f"points add up to {_g(total)} and marks available is {_g(question.marks_available)}; "
                "fix the draft or set accept_as_is to true"
            )
            continue
        target = questions / f"{question.question_id}.json"
        if target.exists():
            still_held[path.stem] = "a question with this id is already imported"
            continue
        target.write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        path.unlink()
        promoted.append(question.question_id)
    return promoted, still_held


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.import_papers", description="Import exam papers into data/local.")
    p.add_argument("--paper-id", help="import only this paper from the manifest, e.g. cp1-2024-04-p1")
    p.add_argument("--promote", action="store_true", help="move held parts that now pass into the question folder")
    p.add_argument("--overwrite", action="store_true", help="re-import parts that are already imported, replacing them")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    if args.promote:
        promoted, still_held = promote(args.root)
        print(f"Promoted {len(promoted)} part(s); {len(still_held)} still held.")
        for qid in promoted:
            print(f"  promoted {qid}")
        for qid, why in still_held.items():
            print(f"  held     {qid}: {why}")
        return 0

    try:
        entries = load_manifest(args.root)
        by_paper: dict[str, list[PartResult]] = {}
        for entry in entries:
            pid = paper_id(int(entry["year"]), entry["sitting"], int(entry["paper_number"]))
            if args.paper_id and pid != args.paper_id:
                continue
            paper, results = import_paper(entry, args.root, args.overwrite)
            by_paper[paper] = results
            status = lambda s: sum(1 for r in results if r.status == s)  # noqa: E731
            print(f"{paper}: {len(results)} part(s), {status('imported')} imported, {status('held')} held, {status('exists')} already imported")
        if not by_paper:
            raise ImportError_(f"no paper {args.paper_id!r} in the manifest" if args.paper_id else "the manifest lists no papers")
    except (ImportError_, FileNotFoundError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    path = report_path(args.root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_report(by_paper), encoding="utf-8")
    every = [r for results in by_paper.values() for r in results]
    print(f"Total: {sum(r.status == 'imported' for r in every)} imported, {sum(r.status == 'held' for r in every)} held for review.")
    print("Review report: data/local/review/import_report.md")
    print("Imported questions are 'unclassified'. Next: python -m marker.draft_types")
    return 0


if __name__ == "__main__":
    sys.exit(main())
