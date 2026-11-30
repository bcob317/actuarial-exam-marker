import pytest

from marker.judge import JudgeError, JudgeResponse, Judgement, PointJudgement, StubJudge, Usage
from marker.pipeline import MarkingError, mark_answer
from marker.schema import load_questions

QUOTES = {"p1": "absorbs unexpected losses", "p2": "The regulator requires it", "p3": "Customers trust"}


def _response(marks: dict[str, float], ids=("p1", "p2", "p3")) -> JudgeResponse:
    points = [
        PointJudgement(
            point_id=pid,
            verdict="awarded" if marks.get(pid, 0) else "not_awarded",
            marks=marks.get(pid, 0),
            evidence=[QUOTES.get(pid, "x")] if marks.get(pid, 0) else [],
            reason="r",
        )
        for pid in ids
    ]
    return JudgeResponse(Judgement(points=points), Usage(input_tokens=1000, output_tokens=200), "fake-model")


class ScriptedJudge:
    """Returns a prepared sequence of responses, or raises a prepared exception."""

    name = "fake-model"

    def __init__(self, script):
        self._script = list(script)
        self.calls = 0

    def judge(self, question, answer_text, examples=None, extra_points=False):
        self.calls += 1
        self.last_examples = examples
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_total_is_capped_at_the_question_maximum(question, answer, cfg):
    judge = ScriptedJudge([_response({"p1": 0.5, "p2": 1, "p3": 2})] * 3)
    result = mark_answer(question, answer, judge, cfg)
    assert result.raw_total == 3.5
    assert result.marks == 2
    assert result.capped


def test_median_is_taken_per_point(question, answer, cfg):
    judge = ScriptedJudge([_response({"p2": 1}), _response({"p2": 1, "p1": 0.5}), _response({})])
    result = mark_answer(question, answer, judge, cfg)
    by_id = {p.point_id: p.marks for p in result.points}
    assert by_id == {"p1": 0, "p2": 1, "p3": 0}
    assert result.run_totals == [1, 1.5, 0]
    assert result.run_spread > 0


def test_even_split_resolves_to_the_lower_mark(question, answer, cfg):
    from marker.config import with_overrides

    judge = ScriptedJudge([_response({"p2": 1}), _response({})])
    result = mark_answer(question, answer, judge, with_overrides(cfg, samples=2))
    assert result.marks == 0


def test_output_that_does_not_match_the_scheme_is_retried_once(question, answer, cfg):
    from marker.config import with_overrides

    bad = _response({}, ids=("p1", "p2"))
    judge = ScriptedJudge([bad, _response({"p2": 1})])
    result = mark_answer(question, answer, judge, with_overrides(cfg, samples=1))
    assert judge.calls == 2
    assert result.marks == 1 and result.errors == []
    assert result.usage.input_tokens == 2000  # the failed attempt is still paid for


def test_failed_run_is_recorded_as_an_error_not_a_zero(question, answer, cfg):
    judge = ScriptedJudge([JudgeError("refused"), _response({"p2": 1}), _response({"p2": 1})])
    result = mark_answer(question, answer, judge, cfg)
    assert result.marks == 1
    assert result.run_totals == [1, 1]
    assert len(result.errors) == 1


def test_all_runs_failing_raises_instead_of_returning_zero(question, answer, cfg):
    judge = ScriptedJudge([JudgeError("down")] * 3)
    with pytest.raises(MarkingError):
        mark_answer(question, answer, judge, cfg)


def test_blank_answer_scores_zero_without_calling_the_judge(question, cfg):
    judge = ScriptedJudge([])
    result = mark_answer(question, "   \n", judge, cfg)
    assert result.marks == 0 and judge.calls == 0


def test_result_records_model_prompt_version_usage_and_cost(question, answer, cfg):
    judge = ScriptedJudge([_response({"p2": 1})] * 3)
    result = mark_answer(question, answer, judge, cfg, answer_id="a1")
    assert result.model == "fake-model"
    assert result.prompt_version
    assert result.usage.input_tokens == 3000 and result.usage.output_tokens == 600
    assert result.cost_usd == pytest.approx((3000 * 0.10 + 600 * 0.50) / 1_000_000)
    assert result.settings["samples"] == 3


def test_log_record_contains_no_answer_text(question, answer, cfg):
    judge = ScriptedJudge([_response({"p2": 1})] * 3)
    record = mark_answer(question, answer, judge, cfg).log_record()
    assert "evidence" not in record["points"][0] and "reason" not in record["points"][0]


def test_stub_judge_marks_every_public_sample_within_bounds(cfg):
    from marker.config import with_overrides

    stub_cfg = with_overrides(cfg, kind="stub", samples=1)
    for q in load_questions("public", FIXTURES):
        for a in q.sample_answers:
            result = mark_answer(q, a.text, StubJudge(), stub_cfg, answer_id=a.answer_id)
            assert 0 <= result.marks <= q.max_marks
            assert [p.point_id for p in result.points] == [p.id for p in q.marking_points]


# ── Phase 2: extra credit, calibration examples, confidence ──────────────────

from marker.config import with_overrides  # noqa: E402
from marker.judge import ExtraPoint, JudgementWithExtras  # noqa: E402
from marker.prompts import CalibrationExample  # noqa: E402
from tests.conftest import FIXTURES


def _with_extras(marks, extras):
    base = _response(marks)
    judgement = JudgementWithExtras(
        points=base.judgement.points,
        extra_points=[ExtraPoint(description="d", evidence=[q], reason="r") for q in extras],
    )
    return JudgeResponse(judgement, base.usage, base.model)


def test_extra_credit_is_off_by_default(question, answer, cfg):
    judge = ScriptedJudge([_with_extras({"p2": 1}, ["Customers trust"])] * 3)
    result = mark_answer(question, answer, judge, cfg)
    assert result.extra_marks == 0 and result.marks == 1


def test_extra_credit_is_capped_and_flagged_for_review(question, answer, cfg):
    cfg = with_overrides(cfg, extra_points=True, max_extra_marks=0.5)
    extras = ["Capital absorbs", "Customers trust", "well funded insurer"]
    judge = ScriptedJudge([_with_extras({"p2": 1}, extras)] * 3)
    result = mark_answer(question, answer, judge, cfg)
    assert result.extra_marks == 0.5 and result.marks == 1.5
    assert "extra_credit" in result.review_flags and result.confidence == "medium"


def test_extra_credit_needs_its_own_verified_quote(question, answer, cfg):
    cfg = with_overrides(cfg, extra_points=True)
    # One quote is not in the answer; the other was already used for scheme point p2.
    judge = ScriptedJudge([_with_extras({"p2": 1}, ["made up quote", "The regulator requires it"])] * 3)
    assert mark_answer(question, answer, judge, cfg).extra_marks == 0


def test_extra_credit_cannot_push_the_total_over_the_maximum(question, answer, cfg):
    cfg = with_overrides(cfg, extra_points=True)
    judge = ScriptedJudge([_with_extras({"p1": 0.5, "p2": 1, "p3": 2}, ["well funded insurer"])] * 3)
    assert mark_answer(question, answer, judge, cfg).marks == 2


def test_runs_that_disagree_by_the_threshold_give_low_confidence(question, answer, cfg):
    judge = ScriptedJudge([_response({"p2": 1}), _response({"p2": 1}), _response({})])
    result = mark_answer(question, answer, judge, cfg)
    assert result.confidence == "low" and "runs_disagree" in result.review_flags


def test_small_disagreement_gives_medium_confidence_without_a_flag(question, answer, cfg):
    judge = ScriptedJudge([_response({"p2": 1}), _response({"p2": 1}), _response({"p2": 1, "p1": 0.5})])
    result = mark_answer(question, answer, judge, cfg)
    assert result.confidence == "medium" and result.review_flags == []


def test_agreeing_runs_give_high_confidence(question, answer, cfg):
    result = mark_answer(question, answer, ScriptedJudge([_response({"p2": 1})] * 3), cfg)
    assert result.confidence == "high" and not result.needs_review


def test_a_rejected_quote_in_any_run_is_flagged(question, answer, cfg):
    bad = _response({"p2": 1})
    bad.judgement.points[1].evidence = ["not in the answer"]
    result = mark_answer(question, answer, ScriptedJudge([bad, _response({"p2": 1}), _response({"p2": 1})]), cfg)
    assert result.marks == 1 and "evidence_rejected" in result.review_flags


def test_evidence_requirement_can_be_switched_off(question, answer, cfg):
    bad = _response({"p2": 1})
    bad.judgement.points[1].evidence = ["not in the answer"]
    result = mark_answer(question, answer, ScriptedJudge([bad] * 3), with_overrides(cfg, evidence_required=False))
    assert result.marks == 1


def test_calibration_examples_are_limited_and_never_include_the_answer_itself(question, answer, cfg):
    examples = [CalibrationExample(f"a{i}", "text", {"p1": 0, "p2": 0, "p3": 0}) for i in range(1, 4)]
    judge = ScriptedJudge([_response({})] * 3)
    result = mark_answer(question, answer, judge, with_overrides(cfg, calibration_examples=1), answer_id="a1", examples=examples)
    assert result.examples_used == ["a2"]
    assert [e.answer_id for e in judge.last_examples] == ["a2"]


def test_no_calibration_examples_are_shown_when_the_feature_is_off(question, answer, cfg):
    examples = [CalibrationExample("a9", "text", {"p1": 0, "p2": 0, "p3": 0})]
    judge = ScriptedJudge([_response({})] * 3)
    assert mark_answer(question, answer, judge, cfg, examples=examples).examples_used == []
