"""The marking pipeline: judge N times, validate, take the median per point, cap, flag.

    question + answer ─► judge (N runs) ─► validate ─► median per point ─► cap ─► confidence ─► MarkResult
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .config import Config
from .cost import cost_usd
from .judge import Judge, JudgeError, Usage
from .prompts import PROMPT_VERSION, CalibrationExample
from .schema import Question
from .validate import (
    BASIS_FOLLOW_THROUGH,
    FLAG_EVIDENCE_NOT_FOUND,
    FLAG_NO_EVIDENCE,
    ExtraOutcome,
    JudgeOutputError,
    PointOutcome,
    validate_extras,
    validate_judgement,
)

MAX_ATTEMPTS_PER_RUN = 2  # one retry when the output does not match the scheme

REVIEW_RUNS_DISAGREE = "runs_disagree"
REVIEW_EXTRA_CREDIT = "extra_credit"
REVIEW_EVIDENCE_REJECTED = "evidence_rejected"
REVIEW_RUN_ERRORS = "run_errors"
REVIEW_FOLLOW_THROUGH = "follow_through"


class MarkingError(RuntimeError):
    """No run produced a usable judgement, so there is no mark to report."""


@dataclass
class Run:
    outcomes: list[PointOutcome]
    extras: list[ExtraOutcome]
    raw_total: float
    capped_total: float

    @property
    def extra_marks(self) -> float:
        return sum(e.marks for e in self.extras)


@dataclass
class MarkResult:
    question_id: str
    answer_id: str | None
    max_marks: float
    marks: float                 # final mark: per-point medians plus extra credit, capped at max_marks
    raw_total: float             # the same sum before the cap
    points: list[PointOutcome]   # per-point median outcome
    run_totals: list[float]      # capped total of each successful run
    run_spread: float            # population standard deviation of run_totals
    extra_marks: float = 0.0
    extras: list[ExtraOutcome] = field(default_factory=list)
    confidence: str = "high"     # high | medium | low
    review_flags: list[str] = field(default_factory=list)
    examples_used: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cost_usd: float | None = 0.0
    model: str = ""
    prompt_version: str = PROMPT_VERSION
    settings: dict = field(default_factory=dict)

    @property
    def capped(self) -> bool:
        return self.raw_total > self.max_marks

    @property
    def needs_review(self) -> bool:
        return bool(self.review_flags)

    def to_dict(self) -> dict:
        return {
            "question_id": self.question_id,
            "answer_id": self.answer_id,
            "max_marks": self.max_marks,
            "marks": self.marks,
            "raw_total": self.raw_total,
            "capped": self.capped,
            "points": [p.to_dict() for p in self.points],
            "extra_marks": self.extra_marks,
            "extras": [e.to_dict() for e in self.extras],
            "confidence": self.confidence,
            "review_flags": self.review_flags,
            "examples_used": self.examples_used,
            "run_totals": self.run_totals,
            "run_spread": self.run_spread,
            "errors": self.errors,
            "usage": self.usage.to_dict(),
            "cost_usd": self.cost_usd,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "settings": self.settings,
        }

    def log_record(self) -> dict:
        """The result without answer-derived text, safe to keep in the run log."""
        record = self.to_dict()
        record["points"] = [
            {"point_id": p.point_id, "marks": p.marks, "basis": p.basis, "flags": p.flags} for p in self.points
        ]
        record["extras"] = len(self.extras)
        return record


def cap(total: float, max_marks: float) -> float:
    return min(total, max_marks)


def aggregate(question: Question, runs: list[Run]) -> list[PointOutcome]:
    """Median mark per point across runs.

    Uses the low median, so the result is always a mark some run actually gave
    and an even split resolves to the lower mark. The evidence and reason are
    taken from a run that gave the median mark.
    """
    points = []
    for index, point in enumerate(question.marking_points):
        candidates = [run.outcomes[index] for run in runs]
        median = statistics.median_low([c.marks for c in candidates])
        chosen = next(c for c in candidates if c.marks == median)
        flags = sorted({f for c in candidates for f in c.flags})
        points.append(
            PointOutcome(
                point_id=point.id,
                marks=median,
                verdict=chosen.verdict,
                evidence=chosen.evidence,
                reason=chosen.reason,
                flags=flags,
                basis=chosen.basis,
            )
        )
    return points


def aggregate_extras(runs: list[Run]) -> list[ExtraOutcome]:
    """Extra credit is free text, so it cannot be matched up between runs.

    Take the low median of each run's extra-credit total, and report the extra
    points of a run that gave exactly that total.
    """
    median = statistics.median_low([r.extra_marks for r in runs])
    return next(r.extras for r in runs if r.extra_marks == median)


def assess_confidence(
    run_totals: list[float],
    points: list[PointOutcome],
    extra_marks: float,
    errors: list[str],
    samples: int,
    spread_threshold: float,
) -> tuple[str, list[str]]:
    """Confidence in a mark, and the reasons a human should look at it.

    low     the runs disagree by the threshold or more, or runs failed and fewer than two succeeded
    medium  the runs disagree by less than the threshold, extra credit was given,
            a point was awarded as follow-through, an evidence quote was rejected
            in some run, or a run failed
    high    none of the above
    """
    flags: list[str] = []
    disagreement = max(run_totals) - min(run_totals) if run_totals else 0.0
    if disagreement >= spread_threshold:
        flags.append(REVIEW_RUNS_DISAGREE)
    if extra_marks > 0:
        flags.append(REVIEW_EXTRA_CREDIT)
    if any(f in (FLAG_EVIDENCE_NOT_FOUND, FLAG_NO_EVIDENCE) for p in points for f in p.flags):
        flags.append(REVIEW_EVIDENCE_REJECTED)
    if any(p.marks > 0 and p.basis == BASIS_FOLLOW_THROUGH for p in points):
        flags.append(REVIEW_FOLLOW_THROUGH)   # every follow-through award gets a human look
    if errors:
        flags.append(REVIEW_RUN_ERRORS)

    if REVIEW_RUNS_DISAGREE in flags or (errors and len(run_totals) < min(2, samples)):
        return "low", flags
    if flags or disagreement > 0:
        return "medium", flags
    return "high", flags


def mark_answer(
    question: Question,
    answer_text: str,
    judge: Judge,
    cfg: Config,
    answer_id: str | None = None,
    examples: list[CalibrationExample] | None = None,
) -> MarkResult:
    """Mark one answer. Raises MarkingError if every run fails.

    `examples` are already-marked answers from the train split. At most
    `cfg.calibration_examples` of them are shown to the judge, and never the
    answer being marked.
    """
    settings = cfg.describe()
    examples = [e for e in (examples or []) if e.answer_id != answer_id][: cfg.calibration_examples]

    if not answer_text.strip():
        points = [PointOutcome(p.id, 0.0, "not_awarded", reason="No answer given.") for p in question.marking_points]
        return MarkResult(
            question_id=question.question_id, answer_id=answer_id, max_marks=question.max_marks,
            marks=0.0, raw_total=0.0, points=points, run_totals=[], run_spread=0.0,
            model=judge.name, settings=settings,
        )

    runs: list[Run] = []
    errors: list[str] = []
    usage = Usage()
    model = judge.name

    for run_index in range(cfg.samples):
        for attempt in range(MAX_ATTEMPTS_PER_RUN):
            try:
                response = judge.judge(question, answer_text, examples=examples, extra_points=cfg.extra_points)
            except JudgeError as exc:
                errors.append(f"run {run_index + 1}: {exc}")
                break
            usage = usage + response.usage
            model = response.model
            try:
                outcomes = validate_judgement(question, answer_text, response.judgement, cfg.evidence_required)
            except JudgeOutputError as exc:
                if attempt + 1 == MAX_ATTEMPTS_PER_RUN:
                    errors.append(f"run {run_index + 1}: {exc}")
                continue
            extras = (
                validate_extras(question, answer_text, response.judgement, outcomes, cfg.max_extra_marks)
                if cfg.extra_points
                else []
            )
            raw = sum(o.marks for o in outcomes) + sum(e.marks for e in extras)
            runs.append(Run(outcomes, extras, raw, cap(raw, question.max_marks)))
            break

    if not runs:
        raise MarkingError(
            f"All {cfg.samples} run(s) failed for question {question.question_id}: " + "; ".join(errors)
        )

    points = aggregate(question, runs)
    extras = aggregate_extras(runs)
    extra_marks = sum(e.marks for e in extras)
    raw_total = sum(p.marks for p in points) + extra_marks
    run_totals = [r.capped_total for r in runs]
    confidence, review_flags = assess_confidence(
        run_totals, points, extra_marks, errors, cfg.samples, cfg.spread_threshold
    )
    return MarkResult(
        question_id=question.question_id,
        answer_id=answer_id,
        max_marks=question.max_marks,
        marks=cap(raw_total, question.max_marks),
        raw_total=raw_total,
        points=points,
        run_totals=run_totals,
        run_spread=statistics.pstdev(run_totals) if len(run_totals) > 1 else 0.0,
        extra_marks=extra_marks,
        extras=extras,
        confidence=confidence,
        review_flags=review_flags,
        examples_used=[e.answer_id for e in examples],
        errors=errors,
        usage=usage,
        cost_usd=cost_usd(usage, cfg),
        model=model,
        settings=settings,
    )
