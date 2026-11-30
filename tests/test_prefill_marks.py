"""The pre-filled marks sheet: every point at 0, ready to edit and import."""
import csv

from marker import import_marks, prefill_marks
from marker.import_marks import COLUMNS
from marker.marks import load_marked_set
from marker.schema import get_question


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_sheet_has_one_zero_row_per_point(repo, tmp_path, capsys):
    out = tmp_path / "sheet" / "marks.csv"
    assert prefill_marks.main(["--question", "pub-002", "--answers", "x1", "x2", "--out", str(out), "--data", "public", "--root", str(repo)]) == 0
    rows = read(out)
    points = get_question("pub-002", root=repo).marking_points
    assert list(rows[0]) == COLUMNS
    assert len(rows) == 2 * len(points)
    assert {r["marks_awarded"] for r in rows} == {"0"}
    assert [r["point_id"] for r in rows[: len(points)]] == [p.id for p in points]
    assert [float(r["max_marks"]) for r in rows[: len(points)]] == [p.marks for p in points]
    assert {r["marker"] for r in rows} == {"ben"} and {r["comment"] for r in rows} == {""}
    assert "Wrote 14 row(s) for 2 answer(s)" in capsys.readouterr().out


def test_sheet_never_contains_marking_scheme_text(repo, tmp_path):
    out = tmp_path / "marks.csv"
    prefill_marks.main(["--question", "pub-001", "--answers", "x1", "--out", str(out), "--data", "local", "--root", str(repo)])
    text = out.read_text()
    assert not any(p.description in text for p in get_question("pub-001", root=repo).marking_points)


def test_prefilled_sheet_imports_after_editing_only_the_awarded_points(repo, tmp_path):
    folder = tmp_path / "sheet"
    out = folder / "marks.csv"
    prefill_marks.main(["--question", "pub-003", "--answers", "x1", "--out", str(out), "--data", "public", "--root", str(repo)])
    rows = read(out)
    rows[0]["marks_awarded"] = "1"                     # award p1 only
    with open(out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    (folder / "answers").mkdir()
    (folder / "answers" / "x1.md").write_text("v = 1/1.05")

    assert import_marks.main(["--csv", str(out), "--dest", "public", "--root", str(repo)]) == 0
    marking = load_marked_set("marks", "public", repo)[0].markings["ben"]
    assert marking.points == {"p1": 1, "p2": 0, "p3": 0} and marking.total == 1


def test_append_adds_another_question_and_a_second_round(repo, tmp_path):
    out = tmp_path / "marks.csv"
    base = ["--out", str(out), "--data", "public", "--root", str(repo)]
    assert prefill_marks.main(["--question", "pub-003", "--answers", "x1", *base]) == 0
    assert prefill_marks.main(["--question", "pub-001", "--answers", "y1", "--append", *base]) == 0
    assert prefill_marks.main(["--question", "pub-003", "--answers", "x1", "--marker", "ben_r2", "--append", *base]) == 0
    rows = read(out)
    assert len(rows) == 3 + 7 + 3
    assert out.read_text().count("question_id,answer_id") == 1      # one header


def test_existing_sheet_is_not_overwritten(repo, tmp_path, capsys):
    out = tmp_path / "marks.csv"
    base = ["--question", "pub-003", "--answers", "x1", "--out", str(out), "--data", "public", "--root", str(repo)]
    assert prefill_marks.main(base) == 0
    before = out.read_text()
    assert prefill_marks.main(base) == 2
    assert "already exists" in capsys.readouterr().err
    assert prefill_marks.main([*base, "--append"]) == 2             # same answer and marker again
    assert out.read_text() == before


def test_pairs_file_covers_several_questions(repo, tmp_path):
    pairs = tmp_path / "pairs.csv"
    pairs.write_text("question_id,answer_id\npub-001,y1\n\npub-003,x1\n")
    out = tmp_path / "marks.csv"
    assert prefill_marks.main(["--pairs", str(pairs), "--out", str(out), "--data", "public", "--root", str(repo)]) == 0
    assert [(r["question_id"], r["answer_id"]) for r in read(out)][::7][:2] == [("pub-001", "y1"), ("pub-003", "x1")]


def test_unknown_question_and_missing_arguments_are_errors(repo, tmp_path, capsys):
    out = tmp_path / "marks.csv"
    assert prefill_marks.main(["--question", "nope", "--answers", "x1", "--out", str(out), "--data", "public", "--root", str(repo)]) == 2
    assert "question 'nope' is not in data/public/questions" in capsys.readouterr().err
    assert prefill_marks.main(["--out", str(out), "--root", str(repo)]) == 2
    assert not out.exists()


def test_schemes_can_come_from_a_folder_of_drafts(repo, tmp_path, capsys):
    drafts = tmp_path / "review" / "questions"
    drafts.mkdir(parents=True)
    source = repo / "data" / "public" / "questions" / "pub-003.json"
    (drafts / "draft.json").write_text(source.read_text().replace('"pub-003"', '"draft-1"'))
    out = tmp_path / "review" / "marks.csv"
    args = ["--question", "draft-1", "--answers", "d1", "--out", str(out), "--questions-dir", str(drafts), "--root", str(repo)]
    assert prefill_marks.main(args) == 0
    assert [(r["question_id"], r["point_id"], r["marks_awarded"]) for r in read(out)] == [("draft-1", "p1", "0"), ("draft-1", "p2", "0"), ("draft-1", "p3", "0")]
    assert prefill_marks.main(["--question", "pub-003", "--answers", "x", "--out", str(tmp_path / "o.csv"), "--questions-dir", str(drafts)]) == 2
    assert "is not in" in capsys.readouterr().err
