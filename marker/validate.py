"""Checks a judge's output in code. Nothing the model returns is trusted as a mark.

- Every marking point id must appear exactly once, with no unknown ids.
- Marks are clamped to the point's value and floored to a half-mark step.
- Every evidence quote must appear verbatim in the answer. A point with marks
  but no verified quote is not awarded.

Verbatim means the same characters, ignoring only case, spacing, line breaks and
quote style. Calculation questions get one extra allowance, for the way working
is laid out; see `working_in_answer`. Prose never gets it.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .judge import Judgement
from .numeric import (
    FormulaError,
    evaluate,
    exact_tolerance,
    figure_in_answer,
    follow_through_tolerance,
    formula_names,
    within,
)
from .schema import MarkingPoint, Question, floor_to_half

MIN_QUOTE_CHARS = 2
MIN_WORKING_CHARS = 3
EXTRA_POINT_MARKS = 0.5

FLAG_EVIDENCE_NOT_FOUND = "evidence_not_found"
FLAG_NO_EVIDENCE = "no_evidence"
FLAG_MARKS_ADJUSTED = "marks_adjusted"
FLAG_WORKING_MATCH = "evidence_matched_as_working"
FLAG_FOLLOW_THROUGH = "follow_through"                        # awarded on the candidate's own earlier figure
FLAG_FOLLOW_THROUGH_UNVERIFIED = "follow_through_unverified"  # awarded, but the figures to recompute it were not all stated
FLAG_FOLLOW_THROUGH_REJECTED = "follow_through_rejected"      # does not follow from the candidate's own figures
FLAG_VALUE_MISMATCH = "value_mismatch"                        # claimed as exact but the figure is not the scheme's
FLAG_FIGURE_NOT_FOUND = "figure_not_found"                    # the reported figure is not written in the answer

BASIS_EXACT = "exact"
BASIS_FOLLOW_THROUGH = "follow_through"


class JudgeOutputError(ValueError):
    """The judgement does not line up with the marking scheme."""


@dataclass
class PointOutcome:
    point_id: str
    marks: float
    verdict: str
    evidence: list[str] = field(default_factory=list)
    reason: str = ""
    flags: list[str] = field(default_factory=list)
    basis: str = BASIS_EXACT     # "exact" or "follow_through"; only calculation points can be follow-through

    def to_dict(self) -> dict:
        return {
            "point_id": self.point_id,
            "marks": self.marks,
            "verdict": self.verdict,
            "basis": self.basis,
            "evidence": self.evidence,
            "reason": self.reason,
            "flags": self.flags,
        }


@dataclass
class ExtraOutcome:
    """A valid point the candidate made that is not in the marking scheme."""

    description: str
    marks: float
    evidence: list[str]
    reason: str

    def to_dict(self) -> dict:
        return {"description": self.description, "marks": self.marks, "evidence": self.evidence, "reason": self.reason}


# ── Quote matching ───────────────────────────────────────────────────────────

_QUOTE_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-"})
_WHITESPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Fold differences that do not change what was written: spacing, line breaks, case, quote style."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTE_MAP)
    return _WHITESPACE.sub(" ", text).strip().casefold()


def quote_in_answer(quote: str, answer_text: str) -> bool:
    """Strict check: the quote is in the answer, ignoring case, spacing and line breaks."""
    q = normalise(quote)
    return len(q) >= MIN_QUOTE_CHARS and q in normalise(answer_text)


# Calculation layouts. Working is written as short lines of symbols, and the same
# line can be set out as "v=1/1.05" or "v = 1 / 1.05", with x, * or × for
# multiplication, "^" or a superscript for powers, and 2,859 or 2859.
_MULTIPLY = str.maketrans({"×": "x", "*": "x", "·": "x"})
_DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")
_CONNECTIVES = re.compile(r"\b(?:with|where|and|so|then|giving|gives|hence|therefore|using|thus)\b|[;]")
_MATHS_CHARS = re.compile(r"[\d=+/]")


def _normalise_working(text: str) -> str:
    text = normalise(text).translate(_MULTIPLY).replace("^", "")
    return _WHITESPACE.sub("", _DIGIT_COMMA.sub("", text))


def working_in_answer(quote: str, answer_text: str) -> bool:
    """Calculation-only check for quotes of working.

    Accepts a quote when it matches the answer after layout differences are
    removed. It also accepts a quote that joins separate lines of working with a
    linking word ("... with v = 1/1.05"), provided every piece is itself found in
    the answer and is working rather than prose: it must contain a digit or an
    operator. A piece that is only words is never accepted this way, so this
    cannot verify a stitched-together sentence.
    """
    answer = _normalise_working(answer_text)
    pieces = [_normalise_working(p) for p in _CONNECTIVES.split(normalise(quote))]
    pieces = [p for p in pieces if p]
    if not pieces:
        return False
    return all(len(p) >= MIN_WORKING_CHARS and _MATHS_CHARS.search(p) and p in answer for p in pieces)


def match_quote(quote: str, answer_text: str, calculation: bool = False) -> str | None:
    """How a quote was verified: "exact", "working" (calculation layouts only) or None."""
    if quote_in_answer(quote, answer_text):
        return "exact"
    if calculation and working_in_answer(quote, answer_text):
        return "working"
    return None


def verdict_for(marks: float, point_marks: float) -> str:
    if marks <= 0:
        return "not_awarded"
    return "awarded" if marks >= point_marks else "partial"


# ── Follow-through ───────────────────────────────────────────────────────────

def check_calculation_point(
    point: MarkingPoint,
    claimed_basis: str,
    figure: float | None,
    own_figures: dict[str, float],
    scheme: dict[str, MarkingPoint],
) -> tuple[bool, str, list[str]]:
    """Decide whether an awarded calculation point stands, and on what basis.

    `figure` is the candidate's own figure for this step, already confirmed to be
    written in the answer, or None. `own_figures` holds the candidate's confirmed
    figures for earlier steps.

    An exact award is checked against the scheme's value. A follow-through award
    is checked against the candidate's own earlier figures: the step's formula is
    recomputed from them, and the candidate's figure must match the result. It
    also needs an earlier figure that really is wrong; otherwise there is nothing
    to follow through from and the step is simply incorrect.

    Returns (keep the marks, basis, flags).
    """
    exact_ok: bool | None = None
    if point.value is not None and figure is not None:
        exact_ok = within(figure, point.value, exact_tolerance(point.value, point.tolerance))
    if exact_ok:
        return True, BASIS_EXACT, []

    follows: bool | None = None
    upstream_slip: bool | None = None
    if point.formula and figure is not None:
        names = formula_names(point.formula)
        if all(n in own_figures for n in names):
            try:
                expected = evaluate(point.formula, own_figures)
                follows = within(figure, expected, follow_through_tolerance(expected, point.tolerance))
            except FormulaError:
                follows = None
            known = [n for n in names if scheme[n].value is not None]
            if known:
                upstream_slip = any(
                    not within(own_figures[n], scheme[n].value, exact_tolerance(scheme[n].value, scheme[n].tolerance))
                    for n in known
                )

    if follows is False:
        # Recomputed from the candidate's own earlier figures, and it does not hold.
        flag = FLAG_FOLLOW_THROUGH_REJECTED if claimed_basis == BASIS_FOLLOW_THROUGH else FLAG_VALUE_MISMATCH
        return False, BASIS_EXACT, [flag]
    if follows and upstream_slip:
        return True, BASIS_FOLLOW_THROUGH, [FLAG_FOLLOW_THROUGH]
    if follows and upstream_slip is None and claimed_basis == BASIS_FOLLOW_THROUGH:
        # It follows, but the scheme gives no figure for the earlier steps to show where the slip was.
        return True, BASIS_FOLLOW_THROUGH, [FLAG_FOLLOW_THROUGH, FLAG_FOLLOW_THROUGH_UNVERIFIED]
    if follows:
        # The earlier figures were right. The step stands unless its own figure misses the scheme's.
        return (True, BASIS_EXACT, []) if exact_ok is None else (False, BASIS_EXACT, [FLAG_VALUE_MISMATCH])
    # The step could not be recomputed: no formula, or a figure was not written down.
    if claimed_basis == BASIS_FOLLOW_THROUGH:
        if exact_ok is False and not point.formula:
            # A wrong figure at a step that depends on nothing earlier is where the mistake was made.
            return False, BASIS_EXACT, [FLAG_FOLLOW_THROUGH_REJECTED]
        return True, BASIS_FOLLOW_THROUGH, [FLAG_FOLLOW_THROUGH, FLAG_FOLLOW_THROUGH_UNVERIFIED]
    if exact_ok is False:
        return False, BASIS_EXACT, [FLAG_VALUE_MISMATCH]
    return True, BASIS_EXACT, []


# ── Scheme points ────────────────────────────────────────────────────────────

def validate_judgement(
    question: Question,
    answer_text: str,
    judgement: Judgement,
    evidence_required: bool = True,
) -> list[PointOutcome]:
    """Turn a raw judgement into checked per-point outcomes, in scheme order."""
    expected = [p.id for p in question.marking_points]
    returned = [j.point_id for j in judgement.points]
    missing = sorted(set(expected) - set(returned))
    unknown = sorted(set(returned) - set(expected))
    duplicated = sorted({i for i in returned if returned.count(i) > 1})
    if missing or unknown or duplicated:
        raise JudgeOutputError(
            f"judgement does not match the scheme "
            f"(missing: {missing}, unknown: {unknown}, duplicated: {duplicated})"
        )

    calculation = question.question_type == "calculation"
    by_id = {j.point_id: j for j in judgement.points}
    scheme = {p.id: p for p in question.marking_points}
    own_figures: dict[str, float] = {}   # the candidate's own figure for each step, once confirmed
    outcomes = []
    for point in question.marking_points:
        j = by_id[point.id]
        flags: list[str] = []
        basis = BASIS_EXACT

        claimed = 0.0 if j.verdict == "not_awarded" else j.marks
        marks = floor_to_half(min(max(claimed, 0.0), point.marks))
        if marks != j.marks:
            flags.append(FLAG_MARKS_ADJUSTED)

        matches = [(q, match_quote(q, answer_text, calculation)) for q in j.evidence]
        verified = [q for q, kind in matches if kind]
        if marks > 0 and not verified:
            flags.append(FLAG_EVIDENCE_NOT_FOUND if j.evidence else FLAG_NO_EVIDENCE)
            if evidence_required:
                marks = 0.0
        elif marks > 0 and not any(kind == "exact" for _, kind in matches):
            flags.append(FLAG_WORKING_MATCH)

        if calculation:
            figure = getattr(j, "candidate_value", None)
            if figure is not None and not figure_in_answer(figure, answer_text):
                flags.append(FLAG_FIGURE_NOT_FOUND)
                figure = None
            if figure is not None:
                own_figures[point.id] = figure   # recorded even when the step earns nothing
            if marks > 0:
                keep, basis, calc_flags = check_calculation_point(
                    point, getattr(j, "basis", BASIS_EXACT), figure, own_figures, scheme
                )
                flags.extend(calc_flags)
                if not keep:
                    marks = 0.0

        outcomes.append(
            PointOutcome(
                point_id=point.id,
                marks=marks,
                verdict=verdict_for(marks, point.marks),
                evidence=verified,
                reason=j.reason,
                flags=flags,
                basis=basis if marks > 0 else BASIS_EXACT,
            )
        )
    return outcomes


# ── Other valid points ───────────────────────────────────────────────────────

def validate_extras(
    question: Question,
    answer_text: str,
    judgement: Judgement,
    outcomes: list[PointOutcome],
    max_extra_marks: float,
) -> list[ExtraOutcome]:
    """Check extra-credit points. Each is worth half a mark and the total is capped.

    An extra point always needs a verified quote, whatever `evidence_required`
    says, and the quote must not be one already used to award a scheme point.
    """
    calculation = question.question_type == "calculation"
    used = {normalise(q) for o in outcomes if o.marks > 0 for q in o.evidence}
    extras: list[ExtraOutcome] = []
    for extra in getattr(judgement, "extra_points", None) or []:
        if len(extras) * EXTRA_POINT_MARKS >= max_extra_marks:
            break
        verified = [q for q in extra.evidence if match_quote(q, answer_text, calculation)]
        fresh = [q for q in verified if normalise(q) not in used]
        if not fresh:
            continue
        used.update(normalise(q) for q in fresh)
        extras.append(ExtraOutcome(extra.description, EXTRA_POINT_MARKS, fresh, extra.reason))
    return extras
