"""Drafting numeric fields for review. The model call is replaced by a scripted drafter."""
import json

import pytest

from marker import draft_numeric
from marker.draft_numeric import PointDraft, SchemeDraft, apply_review, check_draft, draft_questions, review_path, write_review
from marker.schema import DataError, get_question, load_question_file
from tests.conftest import FIXTURES


def strip_numeric(repo, mode="local"):
    """Remove the numeric fields from the calculation question, as an imported scheme would be."""
    path = repo / "data" / mode / "questions" / "pub-003.json"
    data = json.loads(path.read_text())
    for point in data["marking_points"]:
        for f in ("value", "tolerance", "formula"):
            point.pop(f, None)
    path.write_text(json.dumps(data, indent=2))
    return path


GOOD = SchemeDraft(points=[
    PointDraft(point_id="p1", value=0.95238, tolerance=0.0005, formula=None, note="1/1.05"),
    PointDraft(point_id="p2", value=2.7232, tolerance=0.0035, formula="p1 + p1**2 + p1**3", note="sum of powers"),
    PointDraft(point_id="p3", value=2723.25, tolerance=0.5, formula="1000 * p2", note="payment times factor"),
])


def drafter(draft):
    return lambda question, model, effort, max_tokens: draft


def test_consistent_draft_passes_its_checks():
    entries = check_draft(get_question("pub-003", root=FIXTURES), GOOD)
    assert [e["point_id"] for e in entries] == ["p1", "p2", "p3"]
    assert all(e["approved"] is False for e in entries)
    assert any(c.startswith("OK: formula reproduces the value") for c in entries[1]["checks"])
    assert not any(c.startswith("PROBLEM") for e in entries for c in e["checks"])


def test_formula_that_does_not_reproduce_the_value_is_flagged():
    bad = GOOD.model_copy(deep=True)
    bad.points[2].formula = "100 * p2"
    entries = check_draft(get_question("pub-003", root=FIXTURES), bad)
    assert any("PROBLEM: formula gives 272.32" in c for c in entries[2]["checks"])
    assert entries[2]["draft"]["formula"] == "100 * p2"       # kept for the reviewer to see and fix


@pytest.mark.parametrize(
    "formula, expected",
    [("1000 * p3", "earlier points only"), ("abs(p1)", "may only use"), ("1000 * 2", "earlier points only")],
)
def test_unusable_formulas_are_flagged(formula, expected):
    bad = GOOD.model_copy(deep=True)
    bad.points[1].formula = formula
    assert any("PROBLEM" in c and expected in c for c in check_draft(get_question("pub-003", root=FIXTURES), bad)[1]["checks"])


def test_missing_and_unknown_points_are_flagged():
    partial = SchemeDraft(points=[GOOD.points[0], PointDraft(point_id="p9", value=1, tolerance=None, formula=None, note="")])
    entries = check_draft(get_question("pub-003", root=FIXTURES), partial)
    assert any("no entry for this point" in c for c in entries[1]["checks"])
    assert any("unknown point ids" in c for c in entries[0]["checks"])


def test_drafting_writes_a_review_file_and_leaves_the_question_untouched(repo, capsys):
    path = strip_numeric(repo)
    before = path.read_text()
    questions = [load_question_file(path)]
    drafted, failures = draft_questions(questions, "m", "medium", 1000, drafter(GOOD))
    review = write_review(drafted, "local", "m", repo)

    assert not failures
    assert review == repo / "data" / "local" / "review" / "numeric_fields.json"
    assert path.read_text() == before                         # nothing applied
    saved = json.loads(review.read_text())
    assert "Nothing here is used until you approve it" in saved["how_to_review"]
    points = saved["questions"][0]["points"]
    assert points[1]["draft"] == {"value": 2.7232, "tolerance": 0.0035, "formula": "p1 + p1**2 + p1**3"}
    assert points[1]["current"] == {"value": None, "tolerance": None, "formula": None}
    assert all(p["approved"] is False for p in points)


def test_apply_does_nothing_until_a_point_is_approved(repo):
    path = strip_numeric(repo)
    before = path.read_text()
    drafted, _ = draft_questions([load_question_file(path)], "m", "medium", 1000, drafter(GOOD))
    write_review(drafted, "local", "m", repo)
    applied, problems = apply_review("local", repo)
    assert applied == {} and problems == [] and path.read_text() == before


def test_apply_copies_only_the_approved_points(repo):
    path = strip_numeric(repo)
    drafted, _ = draft_questions([load_question_file(path)], "m", "medium", 1000, drafter(GOOD))
    review = write_review(drafted, "local", "m", repo)
    data = json.loads(review.read_text())
    data["questions"][0]["points"][0]["approved"] = True
    data["questions"][0]["points"][1]["approved"] = True
    review.write_text(json.dumps(data))

    applied, problems = apply_review("local", repo)
    assert applied == {"pub-003": 2} and problems == []
    q = load_question_file(path)
    assert q.point("p1").value == 0.95238 and q.point("p2").formula == "p1 + p1**2 + p1**3"
    assert q.point("p3").value is None and q.point("p3").formula is None


def test_apply_refuses_fields_that_make_an_invalid_scheme(repo):
    path = strip_numeric(repo)
    before = path.read_text()
    bad = GOOD.model_copy(deep=True)
    bad.points[1].formula = "1000 * p3"
    drafted, _ = draft_questions([load_question_file(path)], "m", "medium", 1000, drafter(bad))
    review = write_review(drafted, "local", "m", repo)
    data = json.loads(review.read_text())
    data["questions"][0]["points"][1]["approved"] = True
    review.write_text(json.dumps(data))

    applied, problems = apply_review("local", repo)
    assert applied == {} and "not applied" in problems[0] and path.read_text() == before


def test_redrafting_one_question_keeps_the_others_in_the_review_file(repo):
    write_review([{"question_id": "other", "points": []}], "local", "m", repo)
    write_review([{"question_id": "pub-003", "points": []}], "local", "m", repo)
    saved = json.loads(review_path("local", repo).read_text())
    assert [q["question_id"] for q in saved["questions"]] == ["other", "pub-003"]


def test_cli_reports_when_there_is_nothing_to_draft(tmp_path, capsys):
    (tmp_path / "data" / "local" / "questions").mkdir(parents=True)
    assert draft_numeric.main(["--root", str(tmp_path)]) == 2
    assert "No calculation questions found in data/local/questions" in capsys.readouterr().err


def test_schema_errors_do_not_echo_the_file_contents(tmp_path):
    folder = tmp_path / "data" / "local" / "questions"
    folder.mkdir(parents=True)
    secret = "CONFIDENTIAL EXAM TEXT"
    (folder / "q.json").write_text(json.dumps({
        "question_id": "q", "question_type": "essay", "question_text": secret, "max_marks": 1,
        "marking_points": [{"id": "p1", "description": secret, "marks": 0.3}],
    }))
    from marker.schema import load_questions

    with pytest.raises(DataError) as info:
        load_questions("local", tmp_path)
    assert secret not in str(info.value)
    assert "q.json" in str(info.value) and "question_type" in str(info.value)
