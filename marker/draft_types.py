"""Draft the question type (bookwork, application, calculation) of imported questions, for review.

    python -m marker.draft_types             draft for every unclassified question
    python -m marker.draft_types --apply     copy the types you approved into the question files

To review in a spreadsheet instead of the JSON file:

    python -m marker.draft_types --export-csv           write data/<mode>/review/question_types.csv
    python -m marker.draft_types --apply --from-csv     apply the rows with y under approve

Drafting never changes a question file. It writes data/<mode>/review/question_types.json
with "approved": false on every entry. Check each one, correct it if needed, set
"approved": true, then run --apply.

Nothing from a question or scheme is printed: the terminal shows ids and counts only.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from . import REPO_ROOT
from .config import Config, ConfigError, load_config
from .judge import Usage, _usage_from
from .prompts import render_rubric
from .schema import DataError, DataMode, Question, data_dir, load_question_file, load_questions, validation_messages

TYPES = ("bookwork", "application", "calculation")
MAX_PARALLEL = 6

TYPE_SYSTEM_PROMPT = """\
You are classifying one part of an actuarial exam question by the kind of answer it asks \
for. You are given any scenario, the question part, and its marking scheme. Choose one type.

bookwork: the marks are for recalling standard knowledge: definitions, lists, principles \
or descriptions that would be much the same whatever the scenario. The scheme reads like \
course notes.

application: the marks are for applying knowledge to the specific situation in the \
question. The scheme's points refer to the scenario's particular company, product, \
people or circumstances, and a generic list would miss most of them.

calculation: the marks are for numerical working. The scheme sets out figures, formulae \
or steps of arithmetic and a numerical result.

Judge by what the marking scheme rewards, not by the command word alone. A question set \
in a scenario whose scheme is still a generic list is bookwork. If a part mixes types, \
choose the one that most of the marks are for, and say so in the reason.

Give a one-sentence reason that names what decided it, without quoting the question or \
the scheme. A human reviews every draft, so say when it was a close call.\
"""


class TypeDraft(BaseModel):
    question_type: Literal["bookwork", "application", "calculation"]
    reason: str


class DraftError(RuntimeError):
    pass


def review_path(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "review" / "question_types.json"


def build_content(question: Question) -> list[dict]:
    """The scenario goes first and is cached: the parts of one exam question share it."""
    body = (
        f'<question max_marks="{question.max_marks:g}">\n{question.question_text}\n</question>\n\n'
        f"<marking_scheme>\n{render_rubric(question)}\n</marking_scheme>"
    )
    if not question.context:
        return [{"type": "text", "text": body}]
    return [
        {"type": "text", "text": f"<scenario>\n{question.context}\n</scenario>", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": body},
    ]


def request_type(question: Question, model: str, effort: str, max_tokens: int, client=None) -> tuple[TypeDraft, Usage]:
    import anthropic

    client = client or anthropic.Anthropic()
    try:
        response = client.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=TYPE_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_content(question)}],
            output_config={"effort": effort},
            output_format=TypeDraft,
        )
    except anthropic.AuthenticationError as exc:
        raise DraftError("The API rejected the credentials. Put a valid ANTHROPIC_API_KEY in .env.") from exc
    if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
        raise DraftError(f"no usable draft was returned (stop_reason: {response.stop_reason})")
    return response.parsed_output, _usage_from(response.usage)


def draft_types(questions: list[Question], model: str, effort: str, max_tokens: int, drafter=request_type) -> tuple[list[dict], list[str], Usage]:
    def one(q: Question):
        try:
            return q, drafter(q, model, effort, max_tokens), None
        except DraftError as exc:
            return q, None, str(exc)

    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, max(1, len(questions)))) as pool:
        done = list(pool.map(one, questions))

    entries, failures, usage = [], [], Usage()
    for q, result, error in done:
        if error is not None:
            failures.append(f"{q.question_id}: {error}")
            continue
        draft, used = result
        usage = usage + used
        entries.append({
            "question_id": q.question_id,
            "max_marks": q.max_marks,
            "current": q.question_type,
            "draft": draft.question_type,
            "reason": draft.reason,
            "approved": False,
        })
    return entries, failures, usage


def write_review(entries: list[dict], mode: DataMode, model: str, root: Path | None = None) -> Path:
    """Write or update the review file. Earlier entries for other questions are kept, with their approvals."""
    path = review_path(mode, root)
    existing = json.loads(path.read_text(encoding="utf-8"))["questions"] if path.exists() else []
    redrafted = {e["question_id"] for e in entries}
    merged = sorted([e for e in existing if e["question_id"] not in redrafted] + entries, key=lambda e: e["question_id"])
    payload = {
        "how_to_review": (
            "Drafts only. Nothing here is used until you approve it. For each question, check 'draft' "
            "(bookwork, application or calculation), change it if it is wrong, then set 'approved' to true. "
            "Then run: python -m marker.draft_types --apply"
        ),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model,
        "questions": merged,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _apply_types(decisions: dict[str, str], mode: DataMode, root: Path | None = None) -> tuple[list[str], list[str]]:
    """Write each approved type into its question file. Returns (question ids changed, problems)."""
    folder = data_dir(mode, root) / "questions"
    files = {load_question_file(p).question_id: p for p in sorted(folder.glob("*.json"))}
    applied, problems = [], []
    for qid, chosen in decisions.items():
        if chosen not in TYPES:
            problems.append(f"{qid}: {chosen!r} is not one of {', '.join(TYPES)}")
            continue
        if qid not in files:
            problems.append(f"{qid}: no such question in data/{mode}/questions")
            continue
        data = json.loads(files[qid].read_text(encoding="utf-8"))
        if data.get("question_type") == chosen:
            continue
        data["question_type"] = chosen
        try:
            Question.model_validate(data)
        except ValidationError as exc:
            problems.append(f"{qid}: not applied ({validation_messages(exc)})")
            continue
        files[qid].write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        applied.append(qid)
    return applied, problems


def apply_review(mode: DataMode, root: Path | None = None) -> tuple[list[str], list[str]]:
    """Copy the types approved in the review file into the question files."""
    path = review_path(mode, root)
    if not path.exists():
        raise DraftError(f"there is no review file at {path}")
    entries = json.loads(path.read_text(encoding="utf-8"))["questions"]
    decisions = {e["question_id"]: e.get("corrected") or e.get("draft") for e in entries if e.get("approved") is True}
    return _apply_types(decisions, mode, root)


# ── Review as a spreadsheet ──────────────────────────────────────────────────

CSV_COLUMNS = ["part_id", "paper", "drafted_type", "approve", "corrected_type", "question_start"]
QUESTION_START_CHARS = 150
_YES = {"y", "yes", "true", "1", "x", "ok", "approve", "approved"}


def csv_path(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "review" / "question_types.csv"


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in ("part_id", "drafted_type", "approve", "corrected_type") if c not in header]
        if missing:
            raise DraftError(f"{path.name} is missing column(s): {', '.join(missing)}")
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]


def export_csv(mode: DataMode, root: Path | None = None) -> tuple[Path, int, int]:
    """Write the drafts as a spreadsheet to review. Returns (path, rows, rows whose earlier answers were kept).

    Each row has the start of the question so it can be judged without opening
    the paper. It is written under data/<mode>/review/.
    Anything already filled in under approve or corrected_type is kept.
    """
    review = review_path(mode, root)
    if not review.exists():
        raise DraftError(f"there is no review file at {review}; draft the types first")
    entries = json.loads(review.read_text(encoding="utf-8"))["questions"]
    questions = {q.question_id: q for q in load_questions(mode, root)}
    path = csv_path(mode, root)
    earlier = {r["part_id"]: r for r in _read_csv(path)} if path.exists() else {}

    rows, kept = [], 0
    for e in sorted(entries, key=lambda e: e["question_id"]):
        qid = e["question_id"]
        q = questions.get(qid)
        before = earlier.get(qid, {})
        approve, corrected = before.get("approve", ""), before.get("corrected_type", "")
        kept += bool(approve or corrected)
        rows.append({
            "part_id": qid,
            "paper": str((q.source or {}).get("paper") or "") if q else "",
            "drafted_type": e["draft"],
            "approve": approve,
            "corrected_type": corrected,
            "question_start": " ".join(q.question_text.split())[:QUESTION_START_CHARS] if q else "",
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # the BOM lets Excel read it as UTF-8
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path, len(rows), kept


def read_csv_decisions(path: Path) -> tuple[dict[str, str], list[str]]:
    """Read approvals from the spreadsheet. Returns ({part id: type to apply}, problems).

    A row is applied only when `approve` is filled in with a yes. The type applied
    is `corrected_type` when given, otherwise `drafted_type`. A row with a
    problem is reported and skipped, never guessed at.
    """
    decisions: dict[str, str] = {}
    problems: list[str] = []
    for line, row in enumerate(_read_csv(path), start=2):
        qid = row.get("part_id", "")
        approve = row.get("approve", "").lower()
        corrected = row.get("corrected_type", "").lower()
        if not qid:
            if any(row.values()):
                problems.append(f"row {line}: part_id is blank")
            continue
        if corrected and corrected not in TYPES:
            problems.append(f"row {line} ({qid}): corrected_type {corrected!r} is not one of {', '.join(TYPES)}")
            continue
        if not approve:
            if corrected:
                problems.append(f"row {line} ({qid}): corrected_type is filled in but approve is blank; not applied")
            continue
        if approve not in _YES:
            problems.append(f"row {line} ({qid}): approve should be 'y' or blank, found {approve!r}")
            continue
        if qid in decisions:
            problems.append(f"row {line} ({qid}): this part appears more than once")
            continue
        decisions[qid] = corrected or row.get("drafted_type", "").lower()
    return decisions, problems


def apply_csv(mode: DataMode, path: Path | None = None, root: Path | None = None) -> tuple[list[str], list[str], int]:
    """Apply the approvals in the spreadsheet. Returns (question ids changed, problems, rows approved)."""
    path = path or csv_path(mode, root)
    if not path.exists():
        raise DraftError(f"there is no spreadsheet at {path}; write it with --export-csv")
    decisions, problems = read_csv_decisions(path)
    applied, apply_problems = _apply_types(decisions, mode, root)

    # Keep the JSON review file in step, so the two records never disagree.
    review = review_path(mode, root)
    if review.exists():
        data = json.loads(review.read_text(encoding="utf-8"))
        failed = {p.split(":")[0] for p in apply_problems}
        for entry in data["questions"]:
            chosen = decisions.get(entry["question_id"])
            if chosen and entry["question_id"] not in failed:
                entry["approved"] = True
                entry["corrected"] = chosen if chosen != entry.get("draft") else None
        review.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return applied, problems + apply_problems, len(decisions)


def drafting_cost(usage: Usage, cfg: Config) -> float | None:
    price = cfg.pricing.get(cfg.drafting_model)
    if price is None:
        return None
    return (
        usage.input_tokens * price["input"] + usage.output_tokens * price["output"]
        + usage.cache_read_input_tokens * price.get("cache_read", price["input"])
        + usage.cache_creation_input_tokens * price.get("cache_write", price["input"])
    ) / 1_000_000


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.draft_types", description="Draft question types for review.")
    p.add_argument("--data", choices=["public", "local"], default="local")
    p.add_argument("--question", help="draft for this question only")
    p.add_argument("--all", action="store_true", help="redraft every question, not only unclassified ones")
    p.add_argument("--model", help="model to draft with; default is drafting.model from config.toml")
    p.add_argument("--apply", action="store_true", help="copy approved types from the review file into the question files")
    p.add_argument("--from-csv", nargs="?", const="", metavar="PATH",
                   help="with --apply: read approvals from the spreadsheet (default data/<mode>/review/question_types.csv)")
    p.add_argument("--export-csv", action="store_true", help="write the drafts to a spreadsheet for review; makes no API calls")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    try:
        if args.from_csv is not None and not args.apply:
            raise DraftError("--from-csv is used together with --apply")
        if args.export_csv:
            path, rows, kept = export_csv(args.data, args.root)
            try:
                shown = path.relative_to(args.root or REPO_ROOT)
            except ValueError:
                shown = path
            print(f"Wrote {rows} row(s) to {shown}." + (f" Kept what was already filled in on {kept} row(s)." if kept else ""))
            print("Put y in 'approve' for each row to use. To change a type, also fill in 'corrected_type'.")
            print("Then run: python -m marker.draft_types --apply --from-csv")
            return 0
        if args.apply:
            if args.from_csv is not None:
                applied, problems, approved = apply_csv(args.data, Path(args.from_csv) if args.from_csv else None, args.root)
                print(f"{approved} row(s) approved in the spreadsheet.")
            else:
                applied, problems = apply_review(args.data, args.root)
            print(f"Applied {len(applied)} approved type(s).")
            for qid in applied:
                print(f"  {qid}")
            for problem in problems:
                print(f"problem: {problem}", file=sys.stderr)
            return 1 if problems else 0

        cfg = load_config(drafting_model=args.model)
        questions = load_questions(args.data, args.root)
        if args.question:
            questions = [q for q in questions if q.question_id == args.question]
        elif not args.all:
            path = review_path(args.data, args.root)
            drafted = {e["question_id"] for e in json.loads(path.read_text(encoding="utf-8"))["questions"]} if path.exists() else set()
            questions = [q for q in questions if q.question_type == "unclassified" and q.question_id not in drafted]
        if not questions:
            print(f"No questions in data/{args.data}/questions need a type drafted.", file=sys.stderr)
            return 2
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / ".env")
        entries, failures, usage = draft_types(questions, cfg.drafting_model, cfg.drafting_effort, cfg.max_tokens)
    except (ConfigError, DataError, DraftError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if entries:
        path = write_review(entries, args.data, cfg.drafting_model, args.root)
        counts = Counter(e["draft"] for e in entries)
        cost = drafting_cost(usage, cfg)
        print(f"Drafted a type for {len(entries)} question(s) with {cfg.drafting_model}: "
              + ", ".join(f"{counts[t]} {t}" for t in TYPES) + ".")
        print(f"Tokens: {usage.input_tokens + usage.cache_read_input_tokens + usage.cache_creation_input_tokens} in, "
              f"{usage.output_tokens} out. Cost: " + ("unknown" if cost is None else f"${cost:.2f}") + ".")
        try:
            shown = path.relative_to(args.root or REPO_ROOT)
        except ValueError:
            shown = path
        print(f"Review file: {shown}")
        print('No question file was changed. Set "approved": true on the entries that are right, then run with --apply.')
    for failure in failures:
        print(f"failed: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
