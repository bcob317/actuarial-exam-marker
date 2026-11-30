"""The prompt regression check, run offline with scripted judges."""
import json

import pytest

from marker import regress
from marker.config import with_overrides
from marker.judge import JudgeResponse, Judgement, PointJudgement, StubJudge, Usage
from marker.regress import (
    RegressError, accept, baseline_path, build_report, candidate_path, find_changes, report_path, run_check,
)


def snap(answers: dict, fingerprint="aaa", version="v1", **meta) -> dict:
    base = {
        "set": "samples", "data": "public", "prompt_version": version, "prompt_fingerprint": fingerprint,
        "model": "m", "effort": "medium", "runs": 4, "features": {}, "created": "t", "cost_usd": 0.0,
        "answers": {
            a: {"question_id": "q", "question_hash": "h", "run_totals": totals,
                "median": __import__("statistics").median(totals), "spread": round(__import__("statistics").pstdev(totals), 4), "failed_runs": 0}
            for a, totals in answers.items()
        },
    }
    base.update(meta)
    return base


def test_unchanged_answers_are_not_reported():
    changes = find_changes(snap({"a1": [2, 2, 2, 2]}), snap({"a1": [2, 2, 2, 2]}, fingerprint="bbb"))
    assert changes["changed"] == [] and changes["unchanged"] == 1


def test_a_moved_median_is_reported():
    changes = find_changes(snap({"a1": [2, 2, 2, 2], "a2": [1, 1, 1, 1]}), snap({"a1": [3, 3, 3, 3], "a2": [1, 1, 1, 1]}))
    (c,) = changes["changed"]
    assert c["answer_id"] == "a1" and c["median"] == (2, 3) and c["median_changed"] and not c["spread_changed"]


def test_a_change_in_spread_alone_is_reported():
    changes = find_changes(snap({"a1": [2, 2, 2, 2]}), snap({"a1": [2, 2, 2, 3]}))
    (c,) = changes["changed"]
    assert c["spread_changed"] and not c["median_changed"] and c["spread"][0] == 0


def test_added_removed_and_rescheduled_answers_are_listed_separately():
    old = snap({"a1": [2, 2], "gone": [1, 1]})
    new = snap({"a1": [2, 2], "new": [1, 1]})
    new["answers"]["a1"]["question_hash"] = "different"
    changes = find_changes(old, new)
    assert changes["added"] == ["new"] and changes["removed"] == ["gone"] and changes["scheme_changed"] == ["a1"]


def test_report_shows_before_and_after_distributions():
    old, new = snap({"a1": [3.5, 3.5, 3.5, 3.5]}), snap({"a1": [3.5, 3, 3, 3]}, fingerprint="bbb", version="v2")
    text = build_report(old, new, find_changes(old, new))
    assert "| a1 | q | 3.5 | 3 | 0 | 0.2165 | 3.5 ×4 | 3 ×3, 3.5 ×1 |" in text
    assert "prompt `v1`" in text and "prompt `v2`" in text
    assert "1 answer(s) changed, 0 did not" in text


def test_report_says_when_the_prompt_is_the_same():
    old, new = snap({"a1": [2, 2]}), snap({"a1": [2, 3]})
    assert "run-to-run variation, not a prompt effect" in build_report(old, new, find_changes(old, new))


# ── The whole check against real files ───────────────────────────────────────

class ShiftedJudge(StubJudge):
    """The stub, except that it never awards the first point of a question."""

    def judge(self, question, answer_text, examples=None, extra_points=False):
        response = super().judge(question, answer_text, examples, extra_points)
        first = response.judgement.points[0]
        response.judgement.points[0] = PointJudgement(point_id=first.point_id, verdict="not_awarded", marks=0, evidence=[], reason="r")
        return response


@pytest.fixture
def stub_cfg(cfg):
    return with_overrides(cfg, kind="stub")


def test_first_run_becomes_the_baseline(repo, stub_cfg):
    status, changes, snapshot = run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    assert status == "first" and changes is None
    saved = json.loads(baseline_path(root=repo).read_text())
    assert saved["runs"] == 3 and len(saved["answers"]) == 7
    assert all(len(a["run_totals"]) == 3 for a in saved["answers"].values())
    assert saved["prompt_fingerprint"] and saved["prompt_version"]


def test_clean_rerun_moves_the_baseline_forward(repo, stub_cfg):
    run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    status, changes, _ = run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    assert status == "clean" and changes["changed"] == []
    assert report_path(root=repo).exists() and not candidate_path(root=repo).exists()


def test_changed_marks_are_reported_and_the_baseline_is_kept_until_accepted(repo, stub_cfg):
    run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    before = baseline_path(root=repo).read_text()

    status, changes, _ = run_check("samples", "public", stub_cfg, 3, ShiftedJudge(), repo)
    assert status == "changed" and changes["changed"]
    assert all(c["median"][1] < c["median"][0] for c in changes["changed"])
    assert baseline_path(root=repo).read_text() == before          # not overwritten
    assert candidate_path(root=repo).exists()
    assert changes["changed"][0]["answer_id"] in report_path(root=repo).read_text()

    accept("samples", "public", repo)
    assert baseline_path(root=repo).read_text() != before
    assert not candidate_path(root=repo).exists()


def test_accept_without_a_pending_run_is_an_error(repo):
    with pytest.raises(RegressError, match="no run waiting"):
        accept("samples", "public", repo)


def test_accept_is_refused_if_the_prompt_changed_since_the_run(repo, stub_cfg, monkeypatch):
    run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    run_check("samples", "public", stub_cfg, 3, ShiftedJudge(), repo)
    monkeypatch.setattr(regress, "prompt_fingerprint", lambda: "something-else")
    with pytest.raises(RegressError, match="prompt has changed since the last run"):
        accept("samples", "public", repo)


def test_runs_with_different_settings_are_not_compared(repo, stub_cfg):
    run_check("samples", "public", stub_cfg, 3, StubJudge(), repo)
    with pytest.raises(RegressError, match="runs: baseline 3, now 5"):
        run_check("samples", "public", stub_cfg, 5, StubJudge(), repo)


def test_sets_in_the_other_data_mode_keep_their_baseline_in_the_gitignored_folder(repo):
    assert baseline_path("myset", "local", repo) == repo / "results" / "local" / "prompt_baseline_myset.json"
    assert baseline_path(root=repo) == repo / "results" / "prompt_baseline.json"


def test_cli_end_to_end_with_the_stub(repo, capsys):
    args = ["--judge", "stub", "--runs", "2", "--root", str(repo)]
    assert regress.main(args) == 0
    assert "this run is now the baseline" in capsys.readouterr().out
    assert regress.main(args) == 0
    assert "No answer changed in median or spread" in capsys.readouterr().out
    assert regress.main(["--judge", "stub", "--runs", "1", "--root", str(repo)]) == 2
