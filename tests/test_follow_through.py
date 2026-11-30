"""Follow-through marking: an early mistake in a calculation is penalised once."""
import pytest

from marker.config import with_overrides
from marker.judge import CalcJudgement, CalcPointJudgement, JudgeResponse, Usage
from marker.numeric import FormulaError, evaluate, figure_in_answer, formula_names, numbers_in
from marker.pipeline import mark_answer
from marker.schema import Question, get_question
from marker.validate import (
    FLAG_FIGURE_NOT_FOUND,
    FLAG_FOLLOW_THROUGH,
    FLAG_FOLLOW_THROUGH_REJECTED,
    FLAG_FOLLOW_THROUGH_UNVERIFIED,
    FLAG_VALUE_MISMATCH,
    validate_judgement,
)
from tests.conftest import FIXTURES


@pytest.fixture
def calc() -> Question:
    """The public calculation question: p1 discount factor, p2 annuity factor, p3 present value."""
    return get_question("pub-003", root=FIXTURES)


def judgement(*points) -> CalcJudgement:
    """Each point: (id, marks, basis, candidate_value, evidence quote)."""
    return CalcJudgement(
        points=[
            CalcPointJudgement(
                point_id=pid, verdict="awarded" if marks else "not_awarded", marks=marks,
                evidence=[quote] if marks else [], reason="r", basis=basis, candidate_value=value,
            )
            for pid, marks, basis, value, quote in points
        ]
    )


def marks_of(outcomes) -> dict[str, float]:
    return {o.point_id: o.marks for o in outcomes}


CORRECT = "v = 1/1.05 = 0.95238\nPV = 1000 x (v + v^2 + v^3)\n= 1000 x 2.72325\n= 2,723.25"
SLIP_STEP_1 = "v = 1/1.05 = 0.9254\nAnnuity factor = v + v^2 + v^3 = 0.9254 + 0.8564 + 0.7925 = 2.5743\nPV = 1000 x 2.5743 = 2,574.30"
# Same slip in step 1, then the wrong method twice: 3v instead of v + v^2 + v^3, and 100 instead of 1000.
SLIP_THEN_WRONG_METHOD = "v = 1/1.05 = 0.9254\nAnnuity factor = 3 x v = 2.7762\nPV = 100 x 2.7762 = 277.62"


# ── The three cases asked for ────────────────────────────────────────────────

def test_slip_in_step_1_with_correct_method_afterwards_loses_only_step_1(calc):
    j = judgement(
        ("p1", 0, "exact", 0.9254, ""),
        ("p2", 1, "follow_through", 2.5743, "0.9254 + 0.8564 + 0.7925 = 2.5743"),
        ("p3", 1, "follow_through", 2574.30, "PV = 1000 x 2.5743 = 2,574.30"),
    )
    out = validate_judgement(calc, SLIP_STEP_1, j)
    assert marks_of(out) == {"p1": 0, "p2": 1, "p3": 1}
    assert [o.basis for o in out] == ["exact", "follow_through", "follow_through"]
    assert all(FLAG_FOLLOW_THROUGH in o.flags and FLAG_FOLLOW_THROUGH_UNVERIFIED not in o.flags for o in out[1:])


def test_wrong_method_after_the_slip_gets_no_follow_through_marks(calc):
    # The judge wrongly claims follow-through for both later steps.
    j = judgement(
        ("p1", 0, "exact", 0.9254, ""),
        ("p2", 1, "follow_through", 2.7762, "Annuity factor = 3 x v = 2.7762"),
        ("p3", 1, "follow_through", 277.62, "PV = 100 x 2.7762 = 277.62"),
    )
    out = validate_judgement(calc, SLIP_THEN_WRONG_METHOD, j)
    assert marks_of(out) == {"p1": 0, "p2": 0, "p3": 0}
    assert all(FLAG_FOLLOW_THROUGH_REJECTED in o.flags for o in out[1:])
    assert all(o.basis == "exact" for o in out)


def test_fully_correct_answer_is_unchanged(calc):
    j = judgement(
        ("p1", 1, "exact", 0.95238, "v = 1/1.05 = 0.95238"),
        ("p2", 1, "exact", 2.72325, "1000 x 2.72325"),
        ("p3", 1, "exact", 2723.25, "= 2,723.25"),
    )
    out = validate_judgement(calc, CORRECT, j)
    assert marks_of(out) == {"p1": 1, "p2": 1, "p3": 1}
    assert all(o.basis == "exact" and o.flags == [] for o in out)


# ── The numeric check itself ─────────────────────────────────────────────────

def test_the_mistaken_step_itself_never_earns_follow_through(calc):
    j = judgement(
        ("p1", 1, "follow_through", 0.9254, "v = 1/1.05 = 0.9254"),
        ("p2", 0, "exact", 2.5743, ""),
        ("p3", 0, "exact", 2574.30, ""),
    )
    out = validate_judgement(calc, SLIP_STEP_1, j)
    assert out[0].marks == 0 and FLAG_FOLLOW_THROUGH_REJECTED in out[0].flags


def test_follow_through_is_checked_against_the_candidates_figure_not_the_schemes(calc):
    # 2,723.25 is the scheme's answer, but it does not follow from the candidate's own factor of 2.5743.
    answer = SLIP_STEP_1.replace("2,574.30", "2,723.25")
    j = judgement(
        ("p1", 0, "exact", 0.9254, ""),
        ("p2", 1, "follow_through", 2.5743, "0.9254 + 0.8564 + 0.7925 = 2.5743"),
        ("p3", 1, "exact", 2723.25, "PV = 1000 x 2.5743 = 2,723.25"),
    )
    out = validate_judgement(calc, answer, j)
    # p3 matches the scheme's value, so it stands as an exact match. p2 is follow-through.
    assert marks_of(out) == {"p1": 0, "p2": 1, "p3": 1}
    assert out[2].basis == "exact"


def test_judge_claiming_exact_for_a_carried_forward_figure_is_reclassified(calc):
    j = judgement(
        ("p1", 0, "exact", 0.9254, ""),
        ("p2", 1, "exact", 2.5743, "0.9254 + 0.8564 + 0.7925 = 2.5743"),
        ("p3", 1, "exact", 2574.30, "PV = 1000 x 2.5743 = 2,574.30"),
    )
    out = validate_judgement(calc, SLIP_STEP_1, j)
    assert [o.basis for o in out[1:]] == ["follow_through", "follow_through"]


def test_slip_in_a_middle_step_is_penalised_once(calc):
    answer = "v = 1/1.05\nPV = 1000 x (v + v^2 + v^3)\n= 1000 x 2.8594\n= 2,859"
    j = judgement(
        ("p1", 1, "exact", None, "v = 1/1.05"),
        ("p2", 0, "exact", 2.8594, ""),
        ("p3", 1, "follow_through", 2859, "= 2,859"),
    )
    out = validate_judgement(calc, answer, j)
    assert marks_of(out) == {"p1": 1, "p2": 0, "p3": 1}
    assert out[2].basis == "follow_through" and FLAG_FOLLOW_THROUGH_UNVERIFIED not in out[2].flags


def test_wrong_figure_with_correct_earlier_steps_is_not_follow_through(calc):
    # v is right, so a wrong annuity factor is a fresh mistake, whatever the judge says.
    answer = "v = 0.95238\nfactor = 2.8594\nPV = 2,859.4"
    j = judgement(
        ("p1", 1, "exact", 0.95238, "v = 0.95238"),
        ("p2", 1, "follow_through", 2.8594, "factor = 2.8594"),
        ("p3", 1, "follow_through", 2859.4, "PV = 2,859.4"),
    )
    out = validate_judgement(calc, answer, j)
    assert marks_of(out) == {"p1": 1, "p2": 0, "p3": 1}
    assert FLAG_FOLLOW_THROUGH_REJECTED in out[1].flags


def test_follow_through_without_the_figures_to_recompute_is_kept_but_marked_unverified(calc):
    # The candidate summed present values and never wrote an annuity factor, so p3 cannot be recomputed.
    answer = "v = 1/1.05 = 0.9524\n= 952.38 + 907.03 + 836.84\n= 2,696.25"
    j = judgement(
        ("p1", 1, "exact", 0.9524, "v = 1/1.05 = 0.9524"),
        ("p2", 0, "exact", None, ""),
        ("p3", 1, "follow_through", 2696.25, "= 2,696.25"),
    )
    out = validate_judgement(calc, answer, j)
    assert out[2].marks == 1 and out[2].basis == "follow_through"
    assert FLAG_FOLLOW_THROUGH_UNVERIFIED in out[2].flags


def test_a_reported_figure_that_is_not_in_the_answer_is_ignored(calc):
    j = judgement(
        ("p1", 1, "exact", 0.95238, "v = 1/1.05 = 0.95238"),
        ("p2", 1, "exact", 2.7232, "1000 x 2.72325"),      # the candidate wrote 2.72325, not 2.7232
        ("p3", 1, "exact", 2723.25, "= 2,723.25"),
    )
    out = validate_judgement(calc, CORRECT, j)
    assert FLAG_FIGURE_NOT_FOUND in out[1].flags and out[1].marks == 1


def test_prose_questions_are_untouched_by_the_numeric_check(question, answer):
    from marker.judge import Judgement, PointJudgement

    j = Judgement(points=[
        PointJudgement(point_id="p1", verdict="awarded", marks=0.5, evidence=["absorbs unexpected losses"], reason="r"),
        PointJudgement(point_id="p2", verdict="not_awarded", marks=0, evidence=[], reason="r"),
        PointJudgement(point_id="p3", verdict="not_awarded", marks=0, evidence=[], reason="r"),
    ])
    out = validate_judgement(question, answer, j)
    assert out[0].marks == 0.5 and out[0].basis == "exact" and out[0].flags == []


# ── Through the pipeline: every follow-through award is flagged for review ───

class FixedJudge:
    name = "fake"

    def __init__(self, j):
        self._j = j

    def judge(self, question, answer_text, examples=None, extra_points=False):
        return JudgeResponse(self._j, Usage(), "fake")


def test_follow_through_award_is_flagged_for_review(calc, cfg):
    j = judgement(
        ("p1", 0, "exact", 0.9254, ""),
        ("p2", 1, "follow_through", 2.5743, "0.9254 + 0.8564 + 0.7925 = 2.5743"),
        ("p3", 1, "follow_through", 2574.30, "PV = 1000 x 2.5743 = 2,574.30"),
    )
    result = mark_answer(calc, SLIP_STEP_1, FixedJudge(j), cfg)
    assert result.marks == 2
    assert "follow_through" in result.review_flags and result.confidence == "medium"
    assert [p["basis"] for p in result.to_dict()["points"]] == ["exact", "follow_through", "follow_through"]
    assert [p["basis"] for p in result.log_record()["points"]] == ["exact", "follow_through", "follow_through"]


def test_fully_correct_answer_is_not_flagged(calc, cfg):
    j = judgement(
        ("p1", 1, "exact", 0.95238, "v = 1/1.05 = 0.95238"),
        ("p2", 1, "exact", 2.72325, "1000 x 2.72325"),
        ("p3", 1, "exact", 2723.25, "= 2,723.25"),
    )
    result = mark_answer(calc, CORRECT, FixedJudge(j), cfg)
    assert result.marks == 3 and result.review_flags == [] and result.confidence == "high"


def test_public_sample_with_the_early_slip_has_follow_through_human_marks(calc):
    slip = next(a for a in calc.sample_answers if a.answer_id == "pub-003-a3")
    assert slip.human_marks == {"p1": 0, "p2": 1, "p3": 1}
    assert slip.text == SLIP_STEP_1


# ── Formulas and figures ─────────────────────────────────────────────────────

def test_formula_evaluation():
    assert evaluate("1000 * p2", {"p2": 2.5}) == 2500
    assert evaluate("p1 + p1**2 + p1**3", {"p1": 0.5}) == pytest.approx(0.875)
    assert evaluate("-(p1 - 2) / 4", {"p1": 6}) == -1
    assert formula_names("p1 * p2 + p1") == ["p1", "p2"]


@pytest.mark.parametrize("formula", ["__import__('os')", "p1.real", "abs(p1)", "p1 if p2 else 0", "p1 +", "'a' * p1"])
def test_formulas_allow_only_arithmetic(formula):
    with pytest.raises(FormulaError):
        formula_names(formula)


def test_numbers_are_read_with_thousands_separators_and_decimals():
    assert numbers_in("= 1000 x 2.5743 = 2,574.30 at 5%") == [1000, 2.5743, 2574.30, 5]
    assert figure_in_answer(2574.3, "PV = 2,574.30") and not figure_in_answer(2574, "PV = 2,574.30")


def test_numbers_inside_names_are_not_figures():
    assert numbers_in("v^2 and p1 and a3") == [2]


@pytest.mark.parametrize(
    "point",
    [
        {"id": "p2", "description": "B", "marks": 1, "formula": "2 * p3"},       # refers to a later point
        {"id": "p2", "description": "B", "marks": 1, "formula": "2 * 3"},        # refers to no point
        {"id": "p2", "description": "B", "marks": 1, "formula": "abs(p1)"},
        {"id": "p2", "description": "B", "marks": 1, "tolerance": 0.1},          # tolerance without a value
    ],
)
def test_scheme_rejects_bad_numeric_fields(point):
    from pydantic import ValidationError

    base = {"question_id": "c", "question_type": "calculation", "question_text": "Calculate.", "max_marks": 2,
            "marking_points": [{"id": "p1", "description": "A", "marks": 1, "value": 2}, point, {"id": "p3", "description": "C", "marks": 1}]}
    with pytest.raises(ValidationError):
        Question.model_validate(base)


def test_numeric_fields_are_rejected_on_prose_questions():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Question.model_validate({"question_id": "b", "question_type": "bookwork", "question_text": "Outline.", "max_marks": 1,
                                 "marking_points": [{"id": "p1", "description": "A", "marks": 1, "value": 3}]})
