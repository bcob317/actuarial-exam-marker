"""Human-marked answers: imported sets, the built-in sample answers, and the train/test split.

Storage, per data mode:

    data/<mode>/marks/<set>.json     the marks of one imported set
    data/<mode>/answers/<id>.md      the answer text (or .txt)
    data/<mode>/splits.json          which split each answer belongs to

The set name "samples" refers to the sample answers stored inside the question files.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .schema import DataError, DataMode, Question, data_dir, load_questions

SAMPLES_SET = "samples"
REMARK_SUFFIX = "_r2"
ANSWER_EXTENSIONS = (".md", ".txt")


@dataclass
class Marking:
    """One marker's marks for one answer. `points` is None when only a total was given."""

    marker: str
    total: float
    points: dict[str, float] | None = None
    comments: dict[str, str] = field(default_factory=dict)
    total_comment: str = ""


@dataclass
class MarkedAnswer:
    question: Question
    answer_id: str
    text: str
    markings: dict[str, Marking]
    split: str | None = None


# ── Paths ────────────────────────────────────────────────────────────────────

def marks_dir(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "marks"


def answers_dir(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "answers"


def splits_path(mode: DataMode, root: Path | None = None) -> Path:
    return data_dir(mode, root) / "splits.json"


def list_sets(mode: DataMode, root: Path | None = None) -> list[str]:
    return sorted(p.stem for p in marks_dir(mode, root).glob("*.json"))


# ── Splits ───────────────────────────────────────────────────────────────────

def load_splits(mode: DataMode, root: Path | None = None) -> dict:
    path = splits_path(mode, root)
    if not path.exists():
        return {"assignments": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def train_target(n_answers: int, train_fraction: float) -> int:
    """How many of a question's answers go to train. Small questions keep everything for testing."""
    if n_answers < 3 or train_fraction <= 0:
        return 0
    return max(1, math.floor(train_fraction * n_answers))


def assign_splits(
    items: list[tuple[str, str]],
    mode: DataMode,
    seed: int,
    train_fraction: float,
    root: Path | None = None,
) -> dict[str, str]:
    """Assign each (question_id, answer_id) to train or test and record it in the split file.

    An answer that already has a split keeps it, so adding answers later never
    moves an existing answer between train and test. New answers are ordered by
    a hash of the seed and their id, which makes the result independent of
    import order.
    """
    data = load_splits(mode, root)
    assignments: dict[str, dict] = data.get("assignments", {})

    by_question: dict[str, list[str]] = {}
    for record_id, record in assignments.items():
        by_question.setdefault(record["question_id"], []).append(record_id)
    new_by_question: dict[str, list[str]] = {}
    for question_id, answer_id in items:
        if answer_id not in assignments:
            new_by_question.setdefault(question_id, []).append(answer_id)

    for question_id, new_ids in new_by_question.items():
        existing = by_question.get(question_id, [])
        train_now = sum(1 for a in existing if assignments[a]["split"] == "train")
        target = train_target(len(existing) + len(new_ids), train_fraction)
        ordered = sorted(new_ids, key=lambda a: hashlib.sha256(f"{seed}:{a}".encode()).hexdigest())
        for answer_id in ordered:
            split = "train" if train_now < target else "test"
            train_now += split == "train"
            assignments[answer_id] = {"question_id": question_id, "split": split}

    if new_by_question:
        path = splits_path(mode, root)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"seed": seed, "train_fraction": train_fraction, "assignments": dict(sorted(assignments.items()))}
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return {a: record["split"] for a, record in assignments.items()}


# ── Loading ──────────────────────────────────────────────────────────────────

def _point_total(question: Question, points: dict[str, float]) -> float:
    return min(sum(points.values()), question.max_marks)


def find_answer_file(folder: Path, answer_id: str) -> Path | None:
    for ext in ANSWER_EXTENSIONS:
        path = folder / f"{answer_id}{ext}"
        if path.exists():
            return path
    return None


def load_sample_answers(mode: DataMode, root: Path | None = None) -> list[MarkedAnswer]:
    splits = {a: r["split"] for a, r in load_splits(mode, root).get("assignments", {}).items()}
    out = []
    for q in load_questions(mode, root):
        for a in q.sample_answers:
            marking = Marking(a.marker, _point_total(q, a.human_marks), dict(a.human_marks), total_comment=a.comment)
            out.append(MarkedAnswer(q, a.answer_id, a.text, {a.marker: marking}, splits.get(a.answer_id)))
    return out


def load_marked_set(name: str, mode: DataMode, root: Path | None = None) -> list[MarkedAnswer]:
    """Load a set of human-marked answers by name. "samples" loads the built-in sample answers."""
    if name == SAMPLES_SET:
        return load_sample_answers(mode, root)
    path = marks_dir(mode, root) / f"{name}.json"
    if not path.exists():
        available = [SAMPLES_SET, *list_sets(mode, root)]
        raise DataError(f"no marks set {name!r} in data/{mode}/marks. Available: {', '.join(available)}")

    if json.loads(path.read_text(encoding="utf-8")).get("corrects"):
        raise DataError(f"set {name!r} is a correction round; load the set it corrects and apply it with load_corrections")
    questions = {q.question_id: q for q in load_questions(mode, root)}
    splits = {a: r["split"] for a, r in load_splits(mode, root).get("assignments", {}).items()}
    out = []
    for entry in json.loads(path.read_text(encoding="utf-8"))["answers"]:
        question = questions.get(entry["question_id"])
        if question is None:
            raise DataError(f"set {name!r} refers to question {entry['question_id']!r}, which is not in data/{mode}/questions")
        answer_path = answers_dir(mode, root) / entry["file"]
        if not answer_path.exists():
            raise DataError(f"set {name!r}: answer file {entry['file']} is missing from data/{mode}/answers")
        markings = {}
        for m in entry["markings"]:
            points = m.get("points")
            total = _point_total(question, points) if points is not None else m["total"]
            markings[m["marker"]] = Marking(m["marker"], total, points, m.get("comments", {}), m.get("total_comment", ""))
        out.append(MarkedAnswer(question, entry["answer_id"], answer_path.read_text(encoding="utf-8"), markings, splits.get(entry["answer_id"])))
    return out


def is_correction_set(name: str, mode: DataMode, root: Path | None = None) -> str | None:
    """The set a correction round corrects, or None for an ordinary set."""
    path = marks_dir(mode, root) / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")).get("corrects") if path.exists() else None


def load_corrections(name: str, mode: DataMode, root: Path | None = None) -> dict[str, Marking]:
    """The markings of a correction round, by answer id. Each replaces the original marker's marks for that answer."""
    path = marks_dir(mode, root) / f"{name}.json"
    if not path.exists():
        raise DataError(f"no correction set {name!r} in data/{mode}/marks")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("corrects"):
        raise DataError(f"set {name!r} is not a correction round")
    questions = {q.question_id: q for q in load_questions(mode, root)}
    out = {}
    for entry in data["answers"]:
        m = entry["markings"][0]
        points = m.get("points")
        total = _point_total(questions[entry["question_id"]], points) if points is not None else m["total"]
        out[entry["answer_id"]] = Marking(m["marker"], total, points, m.get("comments", {}), m.get("total_comment", ""))
    return out


# ── Markers ──────────────────────────────────────────────────────────────────

def is_remark(marker: str) -> bool:
    return marker.endswith(REMARK_SUFFIX)


def primary_marker(answers: list[MarkedAnswer], requested: str | None = None) -> str:
    """The marker whose marks count as ground truth. Second-round markers (`_r2`) never do."""
    markers = sorted({m for a in answers for m in a.markings})
    if requested:
        if requested not in markers:
            raise DataError(f"marker {requested!r} has no marks in this set. Markers present: {', '.join(markers)}")
        return requested
    first_round = [m for m in markers if not is_remark(m)]
    if len(first_round) == 1:
        return first_round[0]
    raise DataError(f"cannot tell which marker is the ground truth; choose one with --marker. Markers present: {', '.join(markers)}")


def remark_pairs(answers: list[MarkedAnswer], marker: str) -> list[tuple[MarkedAnswer, Marking, Marking]]:
    """Answers marked by both `marker` and its second round, `<marker>_r2`."""
    second = marker + REMARK_SUFFIX
    return [(a, a.markings[marker], a.markings[second]) for a in answers if marker in a.markings and second in a.markings]
