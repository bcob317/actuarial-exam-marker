"""Drafting question types for review. The model call is replaced by a scripted drafter."""
import json

import pytest

from marker import draft_types
from marker.draft_types import TypeDraft, apply_review, build_content, review_path, write_review
from marker.config import load_config
from marker.judge import Usage
from marker.schema import load_question_file, load_questions


@pytest.fixture
def unclassified(repo):
    """The example questions copied into the other data mode and marked unclassified, as an import leaves them."""
    for path in (repo / "data" / "local" / "questions").glob("*.json"):
        data = json.loads(path.read_text())
        data["question_type"] = "unclassified"
        for point in data["marking_points"]:
            for f in ("value", "tolerance", "formula"):
                point.pop(f, None)
        path.write_text(json.dumps(data))
    return repo


def drafter(question, model, effort, max_tokens):
    kind = {"pub-001": "bookwork", "pub-002": "application", "pub-003": "calculation"}[question.question_id]
    return TypeDraft(question_type=kind, reason="scripted"), Usage(input_tokens=100, output_tokens=10)


def test_unclassified_questions_load_and_are_marked_as_prose(unclassified):
    questions = load_questions("local", unclassified)
    assert {q.question_type for q in questions} == {"unclassified"}


def test_scenario_is_sent_first_and_cached():
    q = next(q for q in load_questions("public") if q.context)
    content = build_content(q)
    assert "cache_control" in content[0] and q.context in content[0]["text"]
    assert q.question_text in content[1]["text"]


def test_default_drafting_model_is_opus():
    assert load_config().drafting_model == "claude-opus-5-5"


def test_drafting_writes_unapproved_entries_and_changes_no_question(unclassified, monkeypatch, capsys):
    before = {p.name: p.read_text() for p in (unclassified / "data" / "local" / "questions").glob("*.json")}
    monkeypatch.setattr(draft_types, "request_type", drafter)
    monkeypatch.setattr(draft_types, "draft_types", lambda qs, m, e, t: draft_types.__dict__["_orig"](qs, m, e, t, drafter))
    assert draft_types.main(["--root", str(unclassified)]) == 0

    out = capsys.readouterr().out
    assert "Drafted a type for 3 question(s) with claude-opus-5-5: 1 bookwork, 1 application, 1 calculation." in out
    saved = json.loads(review_path("local", unclassified).read_text())
    assert saved["model"] == "claude-opus-5-5"
    assert [(e["question_id"], e["draft"], e["approved"]) for e in saved["questions"]] == [
        ("pub-001", "bookwork", False), ("pub-002", "application", False), ("pub-003", "calculation", False)]
    assert {p.name: p.read_text() for p in (unclassified / "data" / "local" / "questions").glob("*.json")} == before


draft_types.__dict__["_orig"] = draft_types.draft_types


def test_apply_copies_only_approved_types(unclassified):
    entries, _, _ = draft_types._orig(load_questions("local", unclassified), "m", "medium", 100, drafter)
    path = write_review(entries, "local", "m", unclassified)
    assert apply_review("local", unclassified) == ([], [])

    data = json.loads(path.read_text())
    data["questions"][0]["approved"] = True
    data["questions"][1]["approved"] = True
    data["questions"][1]["draft"] = "bookwork"                 # the reviewer disagreed and corrected it
    path.write_text(json.dumps(data))
    applied, problems = apply_review("local", unclassified)
    assert applied == ["pub-001", "pub-002"] and problems == []
    folder = unclassified / "data" / "local" / "questions"
    assert load_question_file(folder / "pub-001.json").question_type == "bookwork"
    assert load_question_file(folder / "pub-002.json").question_type == "bookwork"
    assert load_question_file(folder / "pub-003.json").question_type == "unclassified"


def test_an_invalid_approved_type_is_refused(unclassified):
    path = write_review([{"question_id": "pub-001", "draft": "essay", "approved": True}], "local", "m", unclassified)
    applied, problems = apply_review("local", unclassified)
    assert applied == [] and "'essay' is not one of" in problems[0]
    assert path.exists()


def test_redrafting_keeps_earlier_entries_and_their_approvals(unclassified):
    write_review([{"question_id": "pub-001", "draft": "bookwork", "approved": True}], "local", "m", unclassified)
    write_review([{"question_id": "pub-002", "draft": "application", "approved": False}], "local", "m", unclassified)
    saved = json.loads(review_path("local", unclassified).read_text())["questions"]
    assert [(e["question_id"], e["approved"]) for e in saved] == [("pub-001", True), ("pub-002", False)]


def test_only_questions_without_a_draft_are_drafted_by_default(unclassified, monkeypatch, capsys):
    write_review([{"question_id": "pub-001", "draft": "bookwork", "approved": False}], "local", "m", unclassified)
    seen = []
    monkeypatch.setattr(draft_types, "draft_types",
                        lambda qs, m, e, t: (seen.extend(q.question_id for q in qs), draft_types._orig(qs, m, e, t, drafter))[1])
    assert draft_types.main(["--root", str(unclassified)]) == 0
    assert seen == ["pub-002", "pub-003"]


# ── Review as a spreadsheet ──────────────────────────────────────────────────

import csv  # noqa: E402

from marker.draft_types import CSV_COLUMNS, apply_csv, csv_path, export_csv, read_csv_decisions  # noqa: E402


@pytest.fixture
def drafted(unclassified):
    entries, _, _ = draft_types._orig(load_questions("local", unclassified), "m", "medium", 100, drafter)
    write_review(entries, "local", "m", unclassified)
    return unclassified


def rows_of(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fill(path, changes: dict[str, dict]):
    rows = rows_of(path)
    for row in rows:
        row.update(changes.get(row["part_id"], {}))
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def test_export_writes_the_columns_with_blank_decisions(drafted):
    path, count, kept = export_csv("local", drafted)
    assert path == drafted / "data" / "local" / "review" / "question_types.csv" and count == 3 and kept == 0
    rows = rows_of(path)
    assert list(rows[0]) == CSV_COLUMNS
    assert [(r["part_id"], r["drafted_type"], r["approve"], r["corrected_type"]) for r in rows] == [
        ("pub-001", "bookwork", "", ""), ("pub-002", "application", "", ""), ("pub-003", "calculation", "", "")]
    question = load_question_file(drafted / "data" / "local" / "questions" / "pub-003.json")
    assert rows[2]["question_start"] == question.question_text[:150] and len(rows[2]["question_start"]) == 150


def test_paper_column_comes_from_the_import_source(tmp_path):
    from tests.test_import_papers import META, fake_extractor
    from marker.import_papers import import_paper

    import_paper(META, tmp_path, extractor=fake_extractor())
    write_review([{"question_id": "cp1-2020-04-p1-q01", "draft": "bookwork", "approved": False}], "local", "m", tmp_path)
    path, _, _ = export_csv("local", tmp_path)
    assert rows_of(path)[0]["paper"] == "cp1-2020-04-p1"


def test_nothing_is_applied_from_an_untouched_spreadsheet(drafted):
    export_csv("local", drafted)
    applied, problems, approved = apply_csv("local", root=drafted)
    assert (applied, problems, approved) == ([], [], 0)
    assert {q.question_type for q in load_questions("local", drafted)} == {"unclassified"}


def test_apply_from_csv_uses_approve_and_corrected_type(drafted):
    path, _, _ = export_csv("local", drafted)
    fill(path, {"pub-001": {"approve": "y"}, "pub-002": {"approve": "Yes", "corrected_type": "Bookwork"}})
    applied, problems, approved = apply_csv("local", root=drafted)
    assert applied == ["pub-001", "pub-002"] and problems == [] and approved == 2
    types = {q.question_id: q.question_type for q in load_questions("local", drafted)}
    assert types == {"pub-001": "bookwork", "pub-002": "bookwork", "pub-003": "unclassified"}
    # The JSON review file is kept in step.
    saved = {e["question_id"]: e for e in json.loads(review_path("local", drafted).read_text())["questions"]}
    assert saved["pub-001"]["approved"] is True and saved["pub-001"]["corrected"] is None
    assert saved["pub-002"]["approved"] is True and saved["pub-002"]["corrected"] == "bookwork"
    assert saved["pub-003"]["approved"] is False
    assert apply_review("local", drafted) == ([], [])       # applying from the JSON now changes nothing


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"pub-001": {"approve": "y", "corrected_type": "essay"}}, "corrected_type 'essay' is not one of"),
        ({"pub-001": {"corrected_type": "application"}}, "corrected_type is filled in but approve is blank"),
        ({"pub-001": {"approve": "maybe"}}, "approve should be 'y' or blank, found 'maybe'"),
    ],
)
def test_rows_with_problems_are_reported_and_not_applied(drafted, changes, expected):
    path, _, _ = export_csv("local", drafted)
    fill(path, {**changes, "pub-002": {"approve": "y"}})
    applied, problems, _ = apply_csv("local", root=drafted)
    assert applied == ["pub-002"]                              # the good row still goes through
    assert len(problems) == 1 and expected in problems[0] and "row 2 (pub-001)" in problems[0]
    assert load_question_file(drafted / "data" / "local" / "questions" / "pub-001.json").question_type == "unclassified"


def test_export_again_keeps_what_was_filled_in(drafted):
    path, _, _ = export_csv("local", drafted)
    fill(path, {"pub-002": {"approve": "y", "corrected_type": "bookwork"}})
    _, count, kept = export_csv("local", drafted)
    assert count == 3 and kept == 1
    assert [(r["approve"], r["corrected_type"]) for r in rows_of(path)] == [("", ""), ("y", "bookwork"), ("", "")]


def test_csv_saved_by_excel_with_a_bom_and_extra_columns_still_reads(drafted):
    path, _, _ = export_csv("local", drafted)
    rows = rows_of(path)
    rows[0]["approve"] = "y"
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS + ["my_notes"])
        writer.writeheader()
        writer.writerows({**r, "my_notes": "checked"} for r in rows)
    decisions, problems = read_csv_decisions(path)
    assert decisions == {"pub-001": "bookwork"} and problems == []


def test_cli_export_and_apply_print_no_question_text(drafted, capsys):
    assert draft_types.main(["--export-csv", "--root", str(drafted)]) == 0
    fill(csv_path("local", drafted), {"pub-001": {"approve": "y"}})
    assert draft_types.main(["--apply", "--from-csv", "--root", str(drafted)]) == 0
    out = capsys.readouterr().out
    assert "Wrote 3 row(s)" in out and "1 row(s) approved" in out and "Applied 1 approved type(s)." in out
    for q in load_questions("local", drafted):
        assert q.question_text[:30] not in out


def test_from_csv_needs_apply_and_a_missing_spreadsheet_is_an_error(drafted, capsys):
    assert draft_types.main(["--from-csv", "--root", str(drafted)]) == 2
    assert draft_types.main(["--apply", "--from-csv", "--root", str(drafted)]) == 2
    assert "there is no spreadsheet" in capsys.readouterr().err
