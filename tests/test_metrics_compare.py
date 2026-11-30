"""Metrics, and the comparison report run offline with the stub judge."""
from pathlib import Path

import pytest

from marker import compare, import_marks
from marker.compare import calibration_pool, report_path, run_compare
from marker.config import with_overrides
from marker.marks import load_marked_set
from marker.metrics import EvalRecord, human_agreement, point_confusion, spearman, summarise, summary_table

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "human_marks_template.csv"


def rec(human, marker, qtype="bookwork", hp=None, mp=None, runs=()):
    return EvalRecord("a", "q", qtype, 5, human, marker, hp, mp or {}, list(runs))


def test_mae_bias_and_within_one():
    s = summarise([rec(2, 3), rec(4, 2), rec(1, 1)])
    assert s["mae"] == pytest.approx(1.0)
    assert s["bias"] == pytest.approx(-1 / 3)       # negative: the marker is harsher than the human
    assert s["within_1"] == pytest.approx(2 / 3)


def test_mae_is_reported_per_question_type():
    s = summarise([rec(2, 3, "bookwork"), rec(2, 2, "calculation"), rec(0, 2, "calculation")])
    assert s["mae_by_type"] == {"bookwork": 1.0, "calculation": 1.0}
    assert s["answers_by_type"] == {"bookwork": 1, "calculation": 2}


def test_spearman_known_values():
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 2, 3], [1, 3, 2]) == pytest.approx(0.5)
    assert spearman([1, 2, 2, 3], [1, 2, 2, 3]) == pytest.approx(1.0)   # ties share a rank


def test_spearman_is_undefined_without_variation_or_pairs():
    assert spearman([1, 1, 1], [1, 2, 3]) is None
    assert spearman([1], [1]) is None


def test_point_precision_and_recall():
    human = {"p1": 1, "p2": 0, "p3": 0.5, "p4": 0}
    marker = {"p1": 0.5, "p2": 0.5, "p3": 0, "p4": 0}
    c = point_confusion([(human, marker)])
    assert (c["tp"], c["fp"], c["fn"], c["tn"]) == (1, 1, 1, 1)
    assert c["precision"] == 0.5 and c["recall"] == 0.5
    assert c["exact_agreement"] == 0.25     # only p4 has the same mark


def test_total_only_answers_count_for_totals_but_not_points():
    s = summarise([rec(2, 2, hp={"p1": 1}, mp={"p1": 1}), rec(3, 1, hp=None, mp={"p1": 1})])
    assert s["answers"] == 2 and s["answers_with_point_marks"] == 1
    assert s["point"]["points"] == 1 and s["mae"] == 1.0


def test_run_spread_is_the_mean_standard_deviation_of_run_totals():
    s = summarise([rec(1, 1, runs=[1, 1, 1]), rec(1, 1, runs=[0, 2])])
    assert s["run_spread"] == pytest.approx(0.5)


def test_empty_summary_does_not_crash():
    s = summarise([])
    assert s["mae"] is None and "n/a" in summary_table(s)


def test_human_agreement_between_two_rounds():
    a = human_agreement([(2.0, 2.0, {"p1": 1}, {"p1": 1}), (3.0, 2.5, {"p1": 1, "p2": 1}, {"p1": 1, "p2": 0.5})])
    assert a["mae"] == 0.25 and a["within_1"] == 1.0
    assert a["point"]["exact_agreement"] == pytest.approx(2 / 3)


# ── Comparison report ────────────────────────────────────────────────────────

@pytest.fixture
def stub_cfg(cfg):
    return with_overrides(cfg, kind="stub", samples=1)


def test_compare_writes_a_report_for_an_imported_set(repo, stub_cfg):
    import_marks.main(["--csv", str(TEMPLATE), "--dest", "public", "--root", str(repo)])
    path, summary, failures = run_compare("human_marks_template", "public", stub_cfg, root=repo, log=False)
    assert path == repo / "results" / "compare_human_marks_template.md" and not failures
    assert summary["answers"] == 3 and summary["answers_with_point_marks"] == 2

    text = path.read_text()
    assert "Ground truth: marker `ben`" in text
    assert "Human round 2 vs round 1" in text            # the re-mark ceiling
    assert "| example-book-1 | pub-001 |" in text
    assert "The human gave only a total" in text
    assert "Human comment:" in text


def test_reports_for_the_other_data_mode_go_to_the_gitignored_folder(repo, stub_cfg):
    import_marks.main(["--csv", str(TEMPLATE), "--dest", "local", "--root", str(repo)])
    path, _, _ = run_compare("human_marks_template", "local", stub_cfg, root=repo, log=False)
    assert path == repo / "results" / "local" / "compare_human_marks_template.md"
    assert report_path("x", "local", repo).parent.name == "local"
    assert not (repo / "results" / "compare_human_marks_template.md").exists()


def test_compare_runs_on_the_sample_answers_and_assigns_their_splits(repo, stub_cfg):
    path, summary, _ = run_compare("samples", "public", stub_cfg, root=repo, log=False)
    assert summary["answers"] == 7
    assert (repo / "data" / "public" / "splits.json").exists()
    assert "No answers have a second round" in path.read_text()


def test_calibration_pool_uses_only_train_answers_with_point_marks(repo):
    import_marks.main(["--csv", str(TEMPLATE), "--dest", "public", "--root", str(repo)])
    answers = load_marked_set("human_marks_template", "public", repo)
    for a in answers:
        a.split = "train" if a.answer_id != "example-calc-1" else "test"
    pool = calibration_pool(answers, "ben")
    assert "pub-003" not in pool                       # its only answer is in the test split
    assert "pub-001" not in pool                       # total-only marks cannot calibrate points
    assert [e.answer_id for e in pool["pub-002"]] == ["example-app-1"]


def test_compare_cli_reports_an_unknown_set(repo, capsys):
    assert compare.main(["--marks", "nope", "--judge", "stub", "--root", str(repo)]) == 2
    assert "no marks set 'nope'" in capsys.readouterr().err
