"""Draft the numeric fields (value, tolerance, formula) for calculation questions, for review.

    python -m marker.draft_numeric                    draft for every calculation question
    python -m marker.draft_numeric --question <id>    one question only
    python -m marker.draft_numeric --apply            copy the entries you approved into the question files

Drafting never changes a question file. It writes data/<mode>/review/numeric_fields.json.
Check each point there, correct anything wrong, and set "approved": true on the
ones to use. Only then does --apply write them.

Nothing from a marking scheme is printed: the terminal shows ids and counts only.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ValidationError

from . import REPO_ROOT
from .config import ConfigError, load_config
from .numeric import FormulaError, evaluate, exact_tolerance, formula_names, within
from .prompts import render_question_block
from .schema import DataError, DataMode, Question, data_dir, load_question_file, load_questions, validation_messages

FIELDS = ("value", "tolerance", "formula")

DRAFT_SYSTEM_PROMPT = """\
You are preparing a marking scheme for a calculation question so that marking software can \
check candidates' figures. For each marking point, propose three optional fields.

value: the single figure the scheme gives for that step, as a number. Use null when the \
point is not about a figure (a method, an explanation, a statement), or when the scheme \
gives no figure for it. Give the figure at the precision the scheme states it. If the \
scheme only implies it, work it out and say so in the note.

tolerance: how far from the value a candidate's figure can be and still be right. Use the \
scheme's stated acceptance range when it gives one. Otherwise allow for rounding at the \
precision the scheme uses: half a unit in its last stated decimal place. Use null when \
value is null.

formula: the step written as arithmetic on earlier points' figures, using their ids as \
variables, for example "1000 * p2" or "p1 + p1**2 + p1**3". It may use numbers, earlier \
point ids, + - * / ** and brackets, and nothing else. Give one only when this step's \
figure really is computed from earlier steps' figures plus constants stated in the \
question. Use null for the first figure in a chain, for points that do not depend on \
earlier points, and whenever you are unsure of the relationship. A formula is used to \
give follow-through marks, so a wrong formula would award or refuse marks wrongly: null \
is the safe answer when in doubt.

note: one short sentence saying where the figures came from and anything the reviewer \
should double-check. Do not quote the scheme at length.

A human reviews every field before it is used, so flag doubt in the note rather than \
guessing silently. Return one entry for every marking point id, in the order given.\
"""


class PointDraft(BaseModel):
    point_id: str
    value: float | None
    tolerance: float | None
    formula: str | None
    note: str


class SchemeDraft(BaseModel):
    points: list[PointDraft]


class DraftError(RuntimeError):
    pass


def review_path(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "review" / "numeric_fields.json"


def request_draft(question: Question, model: str, effort: str, max_tokens: int, client=None) -> SchemeDraft:
    """Ask the model for a draft. The request contains the question and its scheme, as marking does."""
    import anthropic

    client = client or anthropic.Anthropic()
    try:
        response = client.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=DRAFT_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": render_question_block(question)}],
            output_config={"effort": effort},
            output_format=SchemeDraft,
        )
    except anthropic.AuthenticationError as exc:
        raise DraftError("The API rejected the credentials. Put a valid ANTHROPIC_API_KEY in .env.") from exc
    if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
        raise DraftError(f"no usable draft was returned (stop_reason: {response.stop_reason})")
    return response.parsed_output


def check_draft(question: Question, draft: SchemeDraft) -> list[dict]:
    """Turn a draft into review entries, running every check that code can run.

    A failed check does not drop the draft. It is recorded on the entry so the
    reviewer sees it.
    """
    by_id = {d.point_id: d for d in draft.points}
    ids = [p.id for p in question.marking_points]
    values: dict[str, float] = {}
    entries = []
    for index, point in enumerate(question.marking_points):
        d = by_id.get(point.id)
        checks: list[str] = []
        proposed = {"value": None, "tolerance": None, "formula": None}
        note = ""
        if d is None:
            checks.append("PROBLEM: the draft has no entry for this point")
        else:
            proposed = {"value": d.value, "tolerance": d.tolerance, "formula": (d.formula or "").strip() or None}
            note = d.note
            if proposed["tolerance"] is not None and (proposed["value"] is None or proposed["tolerance"] < 0):
                checks.append("PROBLEM: tolerance needs a value and must not be negative")
            formula = proposed["formula"]
            if formula:
                try:
                    names = formula_names(formula)
                    later = [n for n in names if n not in ids[:index]]
                    if not names or later:
                        checks.append(f"PROBLEM: formula must refer to earlier points only (found: {later or 'no point ids'})")
                    elif proposed["value"] is None:
                        checks.append("NOTE: formula with no value, so it cannot be checked against the scheme's figure")
                    elif all(n in values for n in names):
                        expected = evaluate(formula, values)
                        tolerance = exact_tolerance(proposed["value"], proposed["tolerance"])
                        if within(expected, proposed["value"], tolerance):
                            checks.append(f"OK: formula reproduces the value from the earlier values ({expected:g})")
                        else:
                            checks.append(
                                f"PROBLEM: formula gives {expected:g} from the earlier values, "
                                f"which is outside {proposed['value']:g} ± {tolerance:g}"
                            )
                    else:
                        missing = [n for n in names if n not in values]
                        checks.append(f"NOTE: formula not checked, because {', '.join(missing)} has no value")
                except FormulaError as exc:
                    checks.append(f"PROBLEM: {exc}")
            if proposed["value"] is not None:
                values[point.id] = proposed["value"]
        entries.append({
            "point_id": point.id,
            "marks": point.marks,
            "current": {f: getattr(point, f) for f in FIELDS},
            "draft": proposed,
            "checks": checks,
            "note": note,
            "approved": False,
        })
    unknown = sorted(set(by_id) - set(ids))
    if unknown and entries:
        entries[0]["checks"].append(f"NOTE: the draft also returned unknown point ids, ignored: {', '.join(unknown)}")
    return entries


def draft_questions(questions: list[Question], model: str, effort: str, max_tokens: int, drafter=request_draft) -> tuple[list[dict], list[str]]:
    drafted, failures = [], []
    for q in questions:
        try:
            draft = drafter(q, model, effort, max_tokens)
        except DraftError as exc:
            failures.append(f"{q.question_id}: {exc}")
            continue
        drafted.append({"question_id": q.question_id, "points": check_draft(q, draft)})
    return drafted, failures


def write_review(drafted: list[dict], mode: DataMode, model: str, root: Path | None = None) -> Path:
    """Write or update the review file. Questions drafted earlier and not redrafted now are kept."""
    path = review_path(mode, root)
    existing = json.loads(path.read_text(encoding="utf-8"))["questions"] if path.exists() else []
    redrafted = {d["question_id"] for d in drafted}
    questions = sorted([q for q in existing if q["question_id"] not in redrafted] + drafted, key=lambda q: q["question_id"])
    payload = {
        "how_to_review": (
            "Drafts only. Nothing here is used until you approve it. For each point, check 'draft' against "
            "the marking scheme, edit it if it is wrong, then set 'approved' to true. Leave 'approved' false "
            "to skip a point. Then run: python -m marker.draft_numeric --apply"
        ),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model,
        "questions": questions,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def apply_review(mode: DataMode, root: Path | None = None) -> tuple[dict[str, int], list[str]]:
    """Copy approved drafts into the question files. A question is written only if it still validates."""
    path = review_path(mode, root)
    if not path.exists():
        raise DraftError(f"there is no review file at {path}")
    review = json.loads(path.read_text(encoding="utf-8"))
    folder = data_dir(mode, root) / "questions"
    files = {load_question_file(p).question_id: p for p in sorted(folder.glob("*.json"))}
    applied: dict[str, int] = {}
    problems: list[str] = []
    for entry in review["questions"]:
        approved = [p for p in entry["points"] if p.get("approved") is True]
        if not approved:
            continue
        qid = entry["question_id"]
        if qid not in files:
            problems.append(f"{qid}: no such question in data/{mode}/questions")
            continue
        data = json.loads(files[qid].read_text(encoding="utf-8"))
        points = {p["id"]: p for p in data["marking_points"]}
        missing = [p["point_id"] for p in approved if p["point_id"] not in points]
        if missing:
            problems.append(f"{qid}: point(s) {', '.join(missing)} are not in the marking scheme")
            continue
        for p in approved:
            for f in FIELDS:
                value = p["draft"].get(f)
                if value is None:
                    points[p["point_id"]].pop(f, None)
                else:
                    points[p["point_id"]][f] = value
        try:
            Question.model_validate(data)
        except ValidationError as exc:
            problems.append(f"{qid}: not applied, the approved fields do not make a valid scheme ({validation_messages(exc)})")
            continue
        files[qid].write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        applied[qid] = len(approved)
    return applied, problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.draft_numeric", description="Draft numeric fields for calculation questions, for review.")
    p.add_argument("--data", choices=["public", "local"], default="local")
    p.add_argument("--question", help="draft for this question only")
    p.add_argument("--model", help="model to draft with; default is drafting.model from config.toml")
    p.add_argument("--apply", action="store_true", help="copy approved entries from the review file into the question files")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    try:
        if args.apply:
            applied, problems = apply_review(args.data, args.root)
            for qid, count in applied.items():
                print(f"{qid}: applied {count} approved point(s)")
            if not applied:
                print("Nothing applied: no point in the review file has \"approved\": true.")
            for problem in problems:
                print(f"problem: {problem}", file=sys.stderr)
            return 1 if problems else 0

        cfg = load_config(drafting_model=args.model)
        questions = [q for q in load_questions(args.data, args.root) if q.question_type == "calculation"]
        if args.question:
            questions = [q for q in questions if q.question_id == args.question]
        if not questions:
            wanted = f"calculation question {args.question!r}" if args.question else "calculation questions"
            print(f"No {wanted} found in data/{args.data}/questions. Nothing to draft.", file=sys.stderr)
            return 2
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / ".env")
        drafted, failures = draft_questions(questions, cfg.drafting_model, cfg.drafting_effort, cfg.max_tokens)
    except (ConfigError, DataError, DraftError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if drafted:
        path = write_review(drafted, args.data, cfg.drafting_model, args.root)
        try:
            shown = path.relative_to(args.root or REPO_ROOT)
        except ValueError:
            shown = path
        for d in drafted:
            proposed = sum(1 for pt in d["points"] if any(v is not None for v in pt["draft"].values()))
            issues = sum(1 for pt in d["points"] for c in pt["checks"] if c.startswith("PROBLEM"))
            print(f"{d['question_id']}: drafted fields for {proposed} of {len(d['points'])} point(s), {issues} check problem(s)")
        print(f"Review file: {shown}")
        print("No question file was changed. Review the drafts, set \"approved\": true where they are right, then run with --apply.")
    for failure in failures:
        print(f"failed: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
