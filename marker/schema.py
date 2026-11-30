"""Data schema for questions, marking schemes and human-marked sample answers.

One JSON file holds one markable question: its text, the maximum mark, the
marking points and any sample answers with a human mark for each point.

Marks work in half-mark steps, as IFoA schemes do. A half-mark point is binary.
A point worth 1 or more can earn any half-mark step up to its value.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import REPO_ROOT
from .numeric import FormulaError, formula_names

SCHEMA_VERSION = 1
# "unclassified" is for imported questions whose type has not been reviewed yet.
# They are marked as prose; calculation handling applies only once a type is approved.
QuestionType = Literal["bookwork", "application", "calculation", "unclassified"]
DataMode = Literal["public", "local"]


def is_half_step(value: float) -> bool:
    return value >= 0 and float(value * 2).is_integer()


def allowed_marks(point_marks: float) -> list[float]:
    """Every mark a point can earn: 0, then half-mark steps up to its value."""
    return [i / 2 for i in range(int(point_marks * 2) + 1)]


def floor_to_half(value: float) -> float:
    return int(value * 2) / 2


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MarkingPoint(_Strict):
    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    marks: float
    alternatives: list[str] = Field(default_factory=list)
    # Calculation points only. `value` is the scheme's figure for this step and
    # `tolerance` how far from it still counts as right. `formula` gives the step
    # in terms of earlier points, e.g. "1000 * p2", so follow-through can be
    # checked against the candidate's own earlier figures.
    value: float | None = None
    tolerance: float | None = None
    formula: str | None = None

    @field_validator("marks")
    @classmethod
    def _marks_are_half_steps(cls, v: float) -> float:
        if v <= 0 or not is_half_step(v):
            raise ValueError("marks must be a positive multiple of 0.5")
        return v


class SampleAnswer(_Strict):
    answer_id: str = Field(min_length=1)
    text: str
    marker: str = Field(min_length=1)
    human_marks: dict[str, float]
    comment: str = ""


class Question(_Strict):
    schema_version: int = SCHEMA_VERSION
    question_id: str = Field(min_length=1)
    title: str = ""
    placeholder: bool = False
    question_type: QuestionType
    context: str | None = None
    question_text: str = Field(min_length=1)
    max_marks: float
    # The total the scheme says its points add up to, when the source states it.
    marks_available: float | None = None
    # Where an imported question came from: ids and numbers only, never text.
    source: dict[str, str | int | float | None] | None = None
    marking_points: list[MarkingPoint] = Field(min_length=1)
    sample_answers: list[SampleAnswer] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_consistency(self) -> "Question":
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {self.schema_version}")
        if self.max_marks <= 0 or not is_half_step(self.max_marks):
            raise ValueError("max_marks must be a positive multiple of 0.5")

        ids = [p.id for p in self.marking_points]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate marking point ids: {dupes}")
        available = sum(p.marks for p in self.marking_points)
        if available < self.max_marks:
            raise ValueError(
                f"marking points total {available} but max_marks is {self.max_marks}; "
                "the maximum would be unreachable"
            )

        for index, point in enumerate(self.marking_points):
            numeric = point.value is not None or point.tolerance is not None or point.formula is not None
            if numeric and self.question_type != "calculation":
                raise ValueError(f"point {point.id}: value, tolerance and formula are for calculation questions only")
            if point.tolerance is not None and (point.tolerance < 0 or point.value is None):
                raise ValueError(f"point {point.id}: tolerance must be non-negative and needs a value")
            if point.formula is not None:
                try:
                    names = formula_names(point.formula)
                except FormulaError as exc:
                    raise ValueError(f"point {point.id}: {exc}") from exc
                earlier = ids[:index]
                bad = [n for n in names if n not in earlier]
                if bad or not names:
                    raise ValueError(f"point {point.id}: formula must refer to earlier points only (problem: {bad or 'no point ids'})")

        answer_ids = [a.answer_id for a in self.sample_answers]
        dupes = sorted({i for i in answer_ids if answer_ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate answer ids: {dupes}")

        by_id = {p.id: p for p in self.marking_points}
        for answer in self.sample_answers:
            unknown = sorted(set(answer.human_marks) - set(by_id))
            missing = sorted(set(by_id) - set(answer.human_marks))
            if unknown or missing:
                raise ValueError(
                    f"answer {answer.answer_id}: human_marks must cover every marking point "
                    f"(unknown: {unknown}, missing: {missing})"
                )
            for pid, awarded in answer.human_marks.items():
                if awarded not in allowed_marks(by_id[pid].marks):
                    raise ValueError(
                        f"answer {answer.answer_id}: {awarded} is not a valid mark for point "
                        f"{pid} (worth {by_id[pid].marks})"
                    )
        return self

    def point(self, point_id: str) -> MarkingPoint:
        return next(p for p in self.marking_points if p.id == point_id)

    def human_total(self, answer: SampleAnswer) -> float:
        """A human's total for an answer, capped at the question maximum."""
        return min(sum(answer.human_marks.values()), self.max_marks)


# ── Loading ──────────────────────────────────────────────────────────────────

class DataError(ValueError):
    pass


def validation_messages(exc: ValidationError) -> str:
    """What is wrong and where, without the offending content.

    pydantic's own message echoes the input, which would print the text of the
    question file. This keeps the field path and the reason only.
    """
    parts = []
    for error in exc.errors(include_input=False, include_url=False):
        where = ".".join(str(x) for x in error["loc"])
        parts.append(f"{where}: {error['msg']}" if where else error["msg"])
    return "; ".join(parts)


def data_dir(mode: DataMode = "public", root: Path | None = None) -> Path:
    return (root or REPO_ROOT) / "data" / mode


def load_question_file(path: Path) -> Question:
    try:
        return Question.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise DataError(f"{path.name}: not valid JSON (line {exc.lineno}, column {exc.colno})") from exc
    except ValidationError as exc:
        raise DataError(f"{path.name}: {validation_messages(exc)}") from exc


def load_questions(mode: DataMode = "public", root: Path | None = None) -> list[Question]:
    """Load every question file for a data mode, sorted by question id."""
    folder = data_dir(mode, root) / "questions"
    questions = [load_question_file(p) for p in sorted(folder.glob("*.json"))]
    ids = [q.question_id for q in questions]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise DataError(f"duplicate question ids in {folder}: {dupes}")
    return sorted(questions, key=lambda q: q.question_id)


def get_question(question_id: str, mode: DataMode = "public", root: Path | None = None) -> Question:
    for q in load_questions(mode, root):
        if q.question_id == question_id:
            return q
    raise DataError(f"no question {question_id!r} in data/{mode}/questions")
