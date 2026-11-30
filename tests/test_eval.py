"""The evaluation harness, offline: the response cache, the arms and the metrics with intervals."""
import json
from types import SimpleNamespace

import pytest

from eval.arms import SingleRun, holistic_params, holistic_runs, median_of, rubric_requests, rubric_runs
from eval.llm import CacheMiss, Reply, Responses, request_key
from eval.report import analyse, follow_through_counts
from eval.run_eval import SETUPS, answer_record, setup_by_key
from marker.judge import Usage, judgement_from_text, request_params
from marker.marks import MarkedAnswer, Marking
from marker.metrics import EvalRecord, bootstrap_intervals, metric_values, paired_mae_difference
from tests.conftest import ANSWER


class FakeClient:
    """Stands in for the Anthropic client: returns queued texts and counts the calls."""

    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **params):
        self.calls += 1
        text = self.texts.pop(0)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", model=params["model"], usage=usage)


def judgement(p1=0.5, p2=0.0, p3=0.0) -> str:
    quotes = {"p1": "Capital absorbs unexpected losses.", "p2": "The regulator requires it.", "p3": "Customers trust a well funded insurer."}
    return json.dumps({"points": [
        {"point_id": pid, "verdict": "awarded" if m else "not_awarded", "marks": m, "evidence": [quotes[pid]] if m else [], "reason": "r"}
        for pid, m in (("p1", p1), ("p2", p2), ("p3", p3))
    ]})


@pytest.fixture
def marked(question) -> MarkedAnswer:
    return MarkedAnswer(question, "t-1-a1", ANSWER, {"ben": Marking("ben", 1.5, {"p1": 0.5, "p2": 1.0, "p3": 0.0})}, "test")


# ── Response cache ───────────────────────────────────────────────────────────

def test_a_response_is_fetched_once_then_replayed_from_the_cache(tmp_path, cfg):
    params = {"model": "claude-haiku-5-5", "max_tokens": 10, "messages": [{"role": "user", "content": "x"}]}
    client = FakeClient(["first", "second"])
    responses = Responses(tmp_path / "cache.jsonl", client=client)
    assert responses.call(params, 0).text == "first"
    assert responses.call(params, 0).text == "first" and client.calls == 1
    assert responses.call(params, 1).text == "second"          # another run index is another response

    reloaded = Responses(tmp_path / "cache.jsonl", live=False)
    assert reloaded.call(params, 1).text == "second"
    with pytest.raises(CacheMiss):
        reloaded.call(params, 2)
    assert request_key(params) != request_key({**params, "max_tokens": 11})


def test_batch_replies_cost_half(cfg):
    usage = Usage(input_tokens=1_000_000, output_tokens=0)
    direct = Reply("", "end_turn", "claude-haiku-5-5", usage, batch=False).cost(cfg)
    assert Reply("", "end_turn", "claude-haiku-5-5", usage, batch=True).cost(cfg) == pytest.approx(direct * cfg.batch_discount)


# ── Arms ─────────────────────────────────────────────────────────────────────

def test_rubric_runs_are_independent_and_come_back_from_the_cache(tmp_path, cfg, marked):
    client = FakeClient([judgement(0.5, 1.0), judgement(0.5, 0.0), judgement(0.5, 1.0)])
    responses = Responses(tmp_path / "c.jsonl", client=client)
    runs = rubric_runs(marked, cfg, responses, 3, [])
    assert [r.total for r in runs] == [1.5, 0.5, 1.5] and client.calls == 3
    assert all(r.calls == 1 and r.cost > 0 for r in runs)
    again = rubric_runs(marked, cfg, Responses(tmp_path / "c.jsonl", live=False), 3, [])
    assert [r.total for r in again] == [1.5, 0.5, 1.5]

    merged = median_of(marked.question, runs)
    assert merged.total == 1.5 and merged.points == {"p1": 0.5, "p2": 1.0, "p3": 0.0}
    assert merged.calls == 3 and merged.cost == pytest.approx(sum(r.cost for r in runs))


def test_batch_requests_match_what_the_runs_will_ask_for(tmp_path, cfg, marked):
    wanted = rubric_requests(marked, cfg, 3, [])
    assert [i for _, i in wanted] == [0, 1, 2]
    responses = Responses(tmp_path / "c.jsonl", client=FakeClient([judgement()] * 3))
    rubric_runs(marked, cfg, responses, 3, [])
    assert all(responses.has(params, i) for params, i in wanted)


def test_a_failed_run_has_no_mark_rather_than_zero(tmp_path, cfg, marked):
    runs = rubric_runs(marked, cfg, Responses(tmp_path / "c.jsonl", live=False), 1, [])
    assert runs[0].total is None and "not in the cache" in runs[0].error
    assert median_of(marked.question, runs).total is None


def test_request_params_carry_the_schema_and_parse_back(cfg, question):
    params = request_params("claude-haiku-5-5", "medium", 16000, question, ANSWER)
    assert params["output_config"]["format"]["type"] == "json_schema" and params["output_config"]["effort"] == "medium"
    assert "temperature" not in params and "tool_choice" not in params
    assert len(judgement_from_text(judgement(), question).points) == 3


def test_holistic_gives_a_total_only_and_keeps_the_scheme_out_when_asked(tmp_path, cfg, marked):
    assert "<marking_scheme>" in holistic_params(marked.question, ANSWER, cfg, True)["messages"][0]["content"]
    blind = holistic_params(marked.question, ANSWER, cfg, False)["messages"][0]["content"]
    assert "<marking_scheme>" not in blind and "To absorb unexpected losses" not in blind

    client = FakeClient([json.dumps({"marks": 1.7, "reason": "r"}), json.dumps({"marks": 9, "reason": "r"}), "not json"])
    runs = holistic_runs(marked, cfg, Responses(tmp_path / "c.jsonl", client=client), 3, True)
    assert [r.total for r in runs] == [1.5, 2.0, None]       # floored to a half mark, capped at the maximum, failure is not zero
    assert runs[0].points is None


# ── Saved records and the report ─────────────────────────────────────────────

def test_setups_add_one_change_at_a_time():
    rubric = [s for s in SETUPS if s["kind"] == "rubric"]
    assert [s["key"] for s in rubric] == ["rubric", "calibration", "extras", "median3"]
    assert (rubric[0]["calibration"], rubric[0]["extras"]) == (0, False)
    assert (rubric[1]["calibration"], rubric[1]["extras"]) == (1, False)
    assert (rubric[2]["calibration"], rubric[2]["extras"]) == (1, True)
    assert setup_by_key("median3")["median"] == 3 and "median" not in rubric[2]


def test_single_run_setup_scores_run_one_and_median_setup_scores_the_median(tmp_path, cfg, marked):
    texts = [judgement(0.5, 0.0), judgement(0.5, 1.0), judgement(0.5, 1.0)] * 3
    runs = rubric_runs(marked, cfg, Responses(tmp_path / "c.jsonl", client=FakeClient(texts)), 9, [])
    single = answer_record(marked, setup_by_key("extras"), runs, "ben")
    assert single["final"]["total"] == 0.5 and single["spread_totals"] == [0.5, 1.5, 1.5]
    median = answer_record(marked, setup_by_key("median3"), runs, "ben")
    assert median["final"]["total"] == 1.5 and median["spread_totals"] == [1.5, 1.5, 1.5]
    assert median["final"]["calls"] == 3 and len(median["single_runs"]) == 9


def _records(errors):
    return [
        EvalRecord(f"a{i}", "q", "bookwork", 5, 2.0 + i % 3, 2.0 + i % 3 + e, {"p1": 1.0, "p2": 0.0}, {"p1": 1.0, "p2": 0.5 if e else 0.0})
        for i, e in enumerate(errors)
    ]


def test_bootstrap_intervals_contain_the_estimate_and_are_reproducible():
    records = _records([0, 0.5, -0.5, 1, 0, 0, -1, 0.5, 0, 1.5])
    values = metric_values(records)
    intervals = bootstrap_intervals(records, resamples=400, seed=1)
    for metric in ("mae", "bias", "within_1", "exact_agreement"):
        low, high = intervals[metric]
        assert low <= values[metric] <= high
    assert intervals == bootstrap_intervals(records, resamples=400, seed=1)
    assert bootstrap_intervals([], resamples=10)["mae"] is None


def test_paired_difference_is_negative_when_the_second_setup_is_closer():
    worse, better = _records([1, 1, -1, 1, -1, 1]), _records([0, 0.5, 0, 0, -0.5, 0])
    observed, (low, high) = paired_mae_difference(worse, better, resamples=400, seed=1)
    assert observed == pytest.approx(-5 / 6) and high < 0


def test_report_counts_follow_through_and_splits_by_source_and_type():
    answers = [
        {"answer_id": "a1", "question_id": "q", "question_type": "calculation", "source": "human", "max_marks": 3,
         "human_total": 2.0, "human_points": {"p1": 0.0, "p2": 1.0, "p3": 1.0}},
        {"answer_id": "a2", "question_id": "q", "question_type": "bookwork", "source": "ai_generated", "max_marks": 3,
         "human_total": 1.0, "human_points": {"p1": 1.0, "p2": 0.0, "p3": 0.0}},
    ]

    def run(total, points, events):
        return {"total": total, "points": points, "cost": 0.01, "calls": 1, "error": "", "input_tokens": 100, "output_tokens": 10, "follow_through": events}

    ft = [{"point": "p2", "kind": "verified", "marker": 1.0, "human": 1.0}, {"point": "p1", "kind": "unverified", "marker": 1.0, "human": 0.0}]
    entry = {"key": "rubric", "kind": "rubric", "per_answer": {
        "a1": {"final": run(2.0, {"p1": 0.0, "p2": 1.0, "p3": 1.0}, ft), "spread_totals": [2.0, 2.0, 1.0], "single_runs": [run(2.0, {}, ft), run(1.0, {}, ft[:1])]},
        "a2": {"final": run(None, None, []), "spread_totals": [], "single_runs": [run(None, None, [])]},
    }}
    result = analyse(answers, entry, seed=1, resamples=50)
    assert result["failed"] == 1 and result["overall"]["n"] == 1
    assert result["by_source"]["human"]["n"] == 1 and result["by_source"]["ai_generated"]["n"] == 0
    assert result["by_type"]["calculation"]["values"]["mae"] == 0 and result["cost_per_100_marks"] == pytest.approx(0.02 / 6 * 100)
    counts = follow_through_counts(entry, answers)
    assert counts["verified"] == {"n": 2, "human_awarded": 2, "same_mark": 2}
    assert counts["unverified"] == {"n": 1, "human_awarded": 0, "same_mark": 0}


def test_correction_round_replaces_the_truth_and_counts_which_way_points_moved():
    from eval.report import correction_summary, with_truth

    answers = [
        {"answer_id": "a1", "human_total": 1.0, "human_points": {"p1": 1.0, "p2": 0.0, "p3": 0.0},
         "corrected": {"marker": "ben_v2", "total": 2.0, "points": {"p1": 0.0, "p2": 1.0, "p3": 1.0}}},
        {"answer_id": "a2", "human_total": 1.0, "human_points": {"p1": 1.0}},
    ]
    per_answer = {"a1": {"final": {"points": {"p1": 1.0, "p2": 1.0, "p3": 0.5}}}, "a2": {"final": {"points": {"p1": 1.0}}}}
    fixed = with_truth(answers, True)
    assert fixed[0]["human_total"] == 2.0 and fixed[1]["human_total"] == 1.0
    assert with_truth(answers, False)[0]["human_total"] == 1.0 and answers[0]["human_total"] == 1.0   # originals kept
    s = correction_summary(answers, per_answer)
    assert (s["answers"], s["points"], s["changed"], s["raised"], s["lowered"]) == (1, 3, 3, 2, 1)
    assert (s["towards"], s["away"], s["same_distance"]) == (1, 1, 1)
