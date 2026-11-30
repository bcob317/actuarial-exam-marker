import pytest

from marker.judge import Judgement, PointJudgement
from marker.validate import (
    FLAG_EVIDENCE_NOT_FOUND,
    FLAG_MARKS_ADJUSTED,
    FLAG_NO_EVIDENCE,
    JudgeOutputError,
    quote_in_answer,
    validate_judgement,
)


def _judgement(*points) -> Judgement:
    return Judgement(
        points=[
            PointJudgement(point_id=pid, verdict=verdict, marks=marks, evidence=evidence, reason="r")
            for pid, verdict, marks, evidence in points
        ]
    )


def _all_missed(**overrides):
    rows = {"p1": ("not_awarded", 0, []), "p2": ("not_awarded", 0, []), "p3": ("not_awarded", 0, [])}
    rows.update(overrides)
    return _judgement(*[(pid, *row) for pid, row in rows.items()])


def test_quote_matching_ignores_case_spacing_and_quote_style():
    answer = "The insurer’s  capital\nabsorbs losses."
    assert quote_in_answer("the insurer's capital absorbs losses", answer)


def test_quote_not_in_answer_is_rejected():
    assert not quote_in_answer("reinsurance reduces volatility", "Capital absorbs losses.")


def test_trivially_short_quote_is_rejected():
    assert not quote_in_answer("a", "Capital absorbs losses.")


def test_verified_evidence_keeps_the_mark(question, answer):
    out = validate_judgement(question, answer, _all_missed(p1=("awarded", 0.5, ["absorbs unexpected losses"])))
    assert out[0].marks == 0.5 and out[0].verdict == "awarded" and out[0].flags == []


def test_fabricated_evidence_loses_the_mark(question, answer):
    out = validate_judgement(question, answer, _all_missed(p1=("awarded", 0.5, ["protects against insolvency"])))
    assert out[0].marks == 0 and out[0].verdict == "not_awarded"
    assert FLAG_EVIDENCE_NOT_FOUND in out[0].flags


def test_marks_without_any_evidence_are_not_awarded(question, answer):
    out = validate_judgement(question, answer, _all_missed(p2=("awarded", 1, [])))
    assert out[1].marks == 0 and FLAG_NO_EVIDENCE in out[1].flags


def test_marks_above_the_point_value_are_clamped(question, answer):
    out = validate_judgement(question, answer, _all_missed(p2=("awarded", 3, ["The regulator requires it"])))
    assert out[1].marks == 1 and FLAG_MARKS_ADJUSTED in out[1].flags


def test_partial_marks_are_floored_to_a_half_step(question, answer):
    out = validate_judgement(question, answer, _all_missed(p3=("partial", 1.3, ["Customers trust"])))
    assert out[2].marks == 1.0 and out[2].verdict == "partial"


def test_half_mark_point_cannot_earn_a_fraction(question, answer):
    out = validate_judgement(question, answer, _all_missed(p1=("partial", 0.3, ["absorbs unexpected losses"])))
    assert out[0].marks == 0


def test_not_awarded_verdict_overrides_marks(question, answer):
    out = validate_judgement(question, answer, _all_missed(p2=("not_awarded", 1, ["The regulator requires it"])))
    assert out[1].marks == 0


def test_negative_marks_become_zero(question, answer):
    out = validate_judgement(question, answer, _all_missed(p2=("partial", -1, ["The regulator requires it"])))
    assert out[1].marks == 0


@pytest.mark.parametrize(
    "points",
    [
        [("p1", "not_awarded", 0, []), ("p2", "not_awarded", 0, [])],  # p3 missing
        [("p1", "not_awarded", 0, []), ("p2", "not_awarded", 0, []), ("p3", "not_awarded", 0, []), ("p9", "awarded", 1, ["x"])],
        [("p1", "not_awarded", 0, []), ("p1", "not_awarded", 0, []), ("p2", "not_awarded", 0, []), ("p3", "not_awarded", 0, [])],
    ],
)
def test_judgement_that_does_not_match_the_scheme_is_an_error(question, answer, points):
    with pytest.raises(JudgeOutputError):
        validate_judgement(question, answer, _judgement(*points))


# ── Calculation layouts ──────────────────────────────────────────────────────

from marker.schema import Question  # noqa: E402
from marker.validate import FLAG_WORKING_MATCH, match_quote, working_in_answer  # noqa: E402

WORKING = "v = 1/1.05\nPV = 1000 x (v + v^2 + v^3)\n= 1000 x 2.8594\n= 2,859"


def test_quote_spanning_a_line_break_already_matches_strictly():
    assert match_quote("v = 1/1.05 PV = 1000 x (v + v^2 + v^3)", WORKING) == "exact"


def test_the_quote_that_failed_on_pub_003_a2_matches_as_working():
    # Two lines of working, joined in reverse order with a linking word.
    quote = "PV = 1000 x (v + v^2 + v^3) with v = 1/1.05"
    assert match_quote(quote, WORKING) is None
    assert match_quote(quote, WORKING, calculation=True) == "working"


@pytest.mark.parametrize(
    "quote",
    ["v=1/1.05", "PV = 1000 × (v + v² + v³)", "1000 * 2.8594", "= 2859", "PV=1000x(v+v^2+v^3)"],
)
def test_layout_differences_in_working_are_accepted(quote):
    assert working_in_answer(quote, WORKING)


@pytest.mark.parametrize(
    "quote",
    [
        "PV = 1000 x 2.7232",                     # a number the candidate never wrote
        "v = 1/1.05 with PV = 2,723",             # one real piece, one invented
        "the method is correct",                  # prose with no working in it
        "discounting with interest",              # prose pieces around a linking word
        "= 2",                                    # too short to identify anything
    ],
)
def test_working_check_still_rejects_what_is_not_in_the_answer(quote):
    assert not working_in_answer(quote, WORKING)


def test_prose_questions_never_get_the_working_allowance(question, answer):
    # `question` is bookwork. Two real phrases stitched in reverse order must fail.
    stitched = "The regulator requires it and Capital absorbs unexpected losses"
    assert match_quote(stitched, answer, calculation=False) is None
    out = validate_judgement(question, answer, _all_missed(p2=("awarded", 1, [stitched])))
    assert out[1].marks == 0


def test_stitched_prose_fails_even_on_a_calculation_question():
    assert not working_in_answer("losses are absorbed and the regulator agrees", "The regulator agrees. Losses are absorbed.")


def test_working_match_is_flagged_on_the_point():
    q = Question.model_validate({
        "question_id": "c", "question_type": "calculation", "question_text": "Calculate.", "max_marks": 1,
        "marking_points": [{"id": "p1", "description": "Method", "marks": 1}],
    })
    j = _judgement(("p1", "awarded", 1, ["PV = 1000 x (v + v^2 + v^3) with v = 1/1.05"]))
    out = validate_judgement(q, WORKING, j)
    assert out[0].marks == 1 and FLAG_WORKING_MATCH in out[0].flags
