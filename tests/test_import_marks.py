"""The human-marks importer: validation, all-or-nothing writes, splits."""
import csv
import json
import shutil
from pathlib import Path

import pytest

from marker import import_marks
from marker.import_marks import COLUMNS, build_plan
from marker.marks import assign_splits, load_marked_set, load_splits, primary_marker, remark_pairs, train_target
from marker.schema import load_questions
from tests.conftest import FIXTURES

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = REPO_ROOT / "templates" / "human_marks_template.csv"


def write_csv(folder: Path, rows: list[dict], answers: dict[str, str], name: str = "marks.csv") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "answers").mkdir(exist_ok=True)
    for answer_id, text in answers.items():
        (folder / "answers" / f"{answer_id}.md").write_text(text)
    path = folder / name
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def row(question_id="pub-003", answer_id="a1", point_id="p1", marks=1, max_marks=1, marker="ben", comment=""):
    return dict(question_id=question_id, answer_id=answer_id, point_id=point_id, marks_awarded=marks, max_marks=max_marks, marker=marker, comment=comment)


def calc_rows(answer_id="a1", marks=(1, 0, 0), marker="ben"):
    return [row(answer_id=answer_id, point_id=f"p{i + 1}", marks=m, marker=marker) for i, m in enumerate(marks)]


def errors_for(repo, tmp_path, rows, answers, dest="public"):
    path = write_csv(tmp_path / "in", rows, answers)
    plan, errors = build_plan(path, path.parent / "answers", dest, "marks", repo)
    assert plan is None
    return "\n".join(errors)


# ── The template and the sample data ─────────────────────────────────────────

def test_template_has_the_documented_columns():
    with open(TEMPLATE, newline="") as f:
        assert next(csv.reader(f)) == COLUMNS


@pytest.mark.parametrize("dest", ["public", "local"])
def test_template_imports_cleanly(repo, dest, capsys):
    assert import_marks.main(["--csv", str(TEMPLATE), "--dest", dest, "--root", str(repo)]) == 0
    assert "Imported set 'human_marks_template'" in capsys.readouterr().out

    answers = {a.answer_id: a for a in load_marked_set("human_marks_template", dest, repo)}
    assert set(answers) == {"example-calc-1", "example-app-1", "example-book-1"}
    assert answers["example-calc-1"].markings["ben"].points == {"p1": 1, "p2": 0, "p3": 1}
    assert answers["example-calc-1"].markings["ben"].comments["p2"]
    assert answers["example-book-1"].markings["ben"].points is None      # total only
    assert answers["example-book-1"].markings["ben"].total == 1.5
    assert answers["example-app-1"].markings["ben_r2"].total == 2.0
    assert answers["example-app-1"].text.startswith("- The insurer has no claims history")
    assert all(a.split in ("train", "test") for a in answers.values())
    other = "local" if dest == "public" else "public"
    assert not (repo / "data" / other / "marks").exists()


def test_template_set_gives_a_ground_truth_marker_and_remark_pairs(repo):
    import_marks.main(["--csv", str(TEMPLATE), "--dest", "public", "--root", str(repo)])
    answers = load_marked_set("human_marks_template", "public", repo)
    assert primary_marker(answers) == "ben"
    assert sorted(a.answer_id for a, _, _ in remark_pairs(answers, "ben")) == ["example-app-1", "example-calc-1"]


def test_sample_data_round_trips_through_the_importer(repo, tmp_path):
    """Export every public sample answer to the CSV format, import it, and get the same marks back."""
    questions = load_questions("public", FIXTURES)
    rows, answers = [], {}
    for q in questions:
        for a in q.sample_answers:
            new_id = f"rt-{a.answer_id}"
            answers[new_id] = a.text
            rows += [
                row(q.question_id, new_id, pid, marks, q.point(pid).marks, "ben", "")
                for pid, marks in a.human_marks.items()
            ]
    path = write_csv(tmp_path / "in", rows, answers, name="roundtrip.csv")
    assert import_marks.main(["--csv", str(path), "--dest", "public", "--root", str(repo)]) == 0

    imported = {a.answer_id: a for a in load_marked_set("roundtrip", "public", repo)}
    assert len(imported) == sum(len(q.sample_answers) for q in questions) == 7
    for q in questions:
        for a in q.sample_answers:
            got = imported[f"rt-{a.answer_id}"]
            assert got.markings["ben"].points == a.human_marks
            assert got.markings["ben"].total == q.human_total(a)
            assert got.text == a.text


# ── Validation ───────────────────────────────────────────────────────────────

def test_unknown_question_and_point_are_reported_with_row_numbers(repo, tmp_path):
    rows = calc_rows() + [row(question_id="nope", answer_id="a2"), row(answer_id="a1", point_id="p9")]
    report = errors_for(repo, tmp_path, rows, {"a1": "x", "a2": "y"})
    assert "row 5: question 'nope' is not in data/public/questions" in report
    assert "row 6: point 'p9' is not in the marking scheme of pub-003" in report


def test_mark_above_max_marks_is_rejected(repo, tmp_path):
    report = errors_for(repo, tmp_path, calc_rows(marks=(2, 0, 0)), {"a1": "x"})
    assert "row 2: marks_awarded 2 is more than max_marks 1" in report


def test_max_marks_must_match_the_scheme(repo, tmp_path):
    rows = calc_rows()
    rows[0]["max_marks"] = 2
    assert "does not match point p1, which is worth 1" in errors_for(repo, tmp_path, rows, {"a1": "x"})


def test_half_mark_point_cannot_take_a_quarter(repo, tmp_path):
    rows = [row("pub-001", "a1", f"p{i}", 0, 0.5) for i in range(1, 8)]
    rows[0]["marks_awarded"] = 0.25
    assert "row 2: marks_awarded 0.25 is not a multiple of 0.5" in errors_for(repo, tmp_path, rows, {"a1": "x"})


def test_every_point_needs_a_row(repo, tmp_path):
    report = errors_for(repo, tmp_path, calc_rows()[:2], {"a1": "x"})
    assert "no row for point(s) p3" in report


def test_total_only_row_needs_the_question_maximum(repo, tmp_path):
    report = errors_for(repo, tmp_path, [row(point_id="", marks=2, max_marks=5)], {"a1": "x"})
    assert "a total-only row needs max_marks 3" in report


def test_total_and_point_rows_cannot_be_mixed(repo, tmp_path):
    rows = calc_rows() + [row(point_id="", marks=1, max_marks=3)]
    assert "mixes a total-only row with per-point rows" in errors_for(repo, tmp_path, rows, {"a1": "x"})


def test_rows_and_answer_files_must_match_both_ways(repo, tmp_path):
    report = errors_for(repo, tmp_path, calc_rows("a1"), {"orphan": "x"})
    assert "answer 'a1' has marks but no file" in report
    assert "answer file orphan.md has no rows in the CSV" in report


def test_second_round_needs_a_first_round(repo, tmp_path):
    report = errors_for(repo, tmp_path, calc_rows(marker="ben_r2"), {"a1": "x"})
    assert "marker 'ben_r2' is a second round" in report


def test_answer_id_already_used_by_a_sample_answer_is_rejected(repo, tmp_path):
    report = errors_for(repo, tmp_path, calc_rows("pub-003-a1"), {"pub-003-a1": "x"})
    assert "already used by the sample answers of question pub-003" in report


def test_wrong_header_and_bad_numbers_are_reported(repo, tmp_path):
    folder = tmp_path / "in"
    (folder / "answers").mkdir(parents=True)
    bad_header = folder / "bad.csv"
    bad_header.write_text("question,answer\nq,a\n")
    _, errors = build_plan(bad_header, folder / "answers", "public", "bad", repo)
    assert "the header must be exactly" in errors[0]

    rows = calc_rows()
    rows[1]["marks_awarded"] = "half"
    assert "row 3: marks_awarded 'half' is not a number" in errors_for(repo, tmp_path, rows, {"a1": "x"})


def test_failed_import_reports_every_problem_and_writes_nothing(repo, tmp_path, capsys):
    rows = calc_rows(marks=(2, 0, 0)) + [row(question_id="nope", answer_id="a2")]
    path = write_csv(tmp_path / "in", rows, {"a1": "x"})
    assert import_marks.main(["--csv", str(path), "--dest", "public", "--root", str(repo)]) == 1
    err = capsys.readouterr().err
    assert "3 problem(s) found. Nothing was imported." in err
    assert not (repo / "data" / "public" / "marks").exists()
    assert not (repo / "data" / "public" / "answers").exists()
    assert not (repo / "data" / "public" / "splits.json").exists()


def test_reimporting_a_set_replaces_it_and_keeps_splits(repo, tmp_path, capsys):
    path = write_csv(tmp_path / "in", calc_rows("a1") + calc_rows("a2"), {"a1": "one", "a2": "two"})
    args = ["--csv", str(path), "--dest", "public", "--root", str(repo)]
    assert import_marks.main(args) == 0
    before = load_splits("public", repo)["assignments"]

    shutil.rmtree(tmp_path / "in")
    path = write_csv(tmp_path / "in", calc_rows("a1", marks=(1, 1, 1)), {"a1": "one, revised"})
    assert import_marks.main(args) == 0
    assert "Replaced set 'marks'" in capsys.readouterr().out
    answers = load_marked_set("marks", "public", repo)
    assert [a.answer_id for a in answers] == ["a1"]
    assert answers[0].text == "one, revised" and answers[0].markings["ben"].total == 3
    assert not (repo / "data" / "public" / "answers" / "a2.md").exists()
    assert load_splits("public", repo)["assignments"]["a1"] == before["a1"]


# ── Splits ───────────────────────────────────────────────────────────────────

def test_train_target_keeps_small_questions_for_testing():
    assert [train_target(n, 0.3) for n in (1, 2, 3, 10)] == [0, 0, 1, 3]


def test_splits_do_not_depend_on_import_order_and_are_recorded(tmp_path):
    items = [("q1", f"a{i}") for i in range(10)]
    first = assign_splits(items, "public", seed=7, train_fraction=0.3, root=tmp_path / "x")
    second = assign_splits(list(reversed(items)), "public", seed=7, train_fraction=0.3, root=tmp_path / "y")
    assert first == second
    assert sorted(first.values()).count("train") == 3
    recorded = json.loads((tmp_path / "x" / "data" / "public" / "splits.json").read_text())
    assert recorded["seed"] == 7 and len(recorded["assignments"]) == 10


def test_a_different_seed_gives_a_different_split(tmp_path):
    items = [("q1", f"a{i}") for i in range(20)]
    a = assign_splits(items, "public", seed=1, train_fraction=0.3, root=tmp_path / "x")
    b = assign_splits(items, "public", seed=2, train_fraction=0.3, root=tmp_path / "y")
    assert a != b


def test_adding_answers_never_moves_an_existing_answer(tmp_path):
    first = assign_splits([("q1", f"a{i}") for i in range(4)], "public", 7, 0.3, tmp_path)
    later = assign_splits([("q1", f"a{i}") for i in range(12)], "public", 7, 0.3, tmp_path)
    assert all(later[a] == split for a, split in first.items())
    assert sorted(later.values()).count("train") == 3


# ── Correction rounds ────────────────────────────────────────────────────────

def test_correction_round_is_stored_beside_the_original_marks_without_changing_them(repo, tmp_path, capsys):
    from marker.marks import is_correction_set, load_corrections

    first = write_csv(tmp_path / "in", calc_rows("a1") + calc_rows("a2"), {"a1": "one", "a2": "two"}, "first.csv")
    assert import_marks.main(["--csv", str(first), "--dest", "public", "--root", str(repo)]) == 0
    original = (repo / "data" / "public" / "marks" / "first.json").read_text()
    splits = (repo / "data" / "public" / "splits.json").read_text()

    fixed = write_csv(tmp_path / "fix", calc_rows("a1", marks=(1, 1, 1), marker="ben_v2"), {}, "fixed.csv")
    assert import_marks.main(["--csv", str(fixed), "--dest", "public", "--corrects", "first", "--root", str(repo)]) == 0
    assert "correction round for set 'first'" in capsys.readouterr().out

    assert (repo / "data" / "public" / "marks" / "first.json").read_text() == original
    assert (repo / "data" / "public" / "splits.json").read_text() == splits
    assert is_correction_set("fixed", "public", repo) == "first" and is_correction_set("first", "public", repo) is None
    corrected = load_corrections("fixed", "public", repo)
    assert set(corrected) == {"a1"} and corrected["a1"].marker == "ben_v2" and corrected["a1"].points == {"p1": 1, "p2": 1, "p3": 1}
    assert load_marked_set("first", "public", repo)[0].markings["ben"].points == {"p1": 1, "p2": 0, "p3": 0}
    with pytest.raises(Exception, match="correction round"):
        load_marked_set("fixed", "public", repo)


def test_correction_round_refuses_an_answer_the_original_set_does_not_have(repo, tmp_path, capsys):
    first = write_csv(tmp_path / "in", calc_rows("a1"), {"a1": "one"}, "first.csv")
    assert import_marks.main(["--csv", str(first), "--dest", "public", "--root", str(repo)]) == 0
    stray = write_csv(tmp_path / "fix", calc_rows("zz", marker="ben_v2"), {}, "fixed.csv")
    assert import_marks.main(["--csv", str(stray), "--dest", "public", "--corrects", "first", "--root", str(repo)]) == 1
    assert "nothing to correct" in capsys.readouterr().err
    assert not (repo / "data" / "public" / "marks" / "fixed.json").exists()
