"""The paper import, tested on invented text. No exam material is used here."""
import json

import pytest

from marker import import_papers
from marker.import_papers import import_paper, paper_id, part_id, promote, reconcile
from marker.paper_parser import mask_rule, parse_marks, parse_question_paper, parse_report
from marker.pdf_text import strip_running_lines
from marker.schema import load_questions

PAPER = """
1 Describe the main features of a widget. [4]
2 A firm makes widgets and sprockets in one factory.
(i) List the costs the firm faces. [2]
(ii) Discuss how the firm could
reduce those costs. [3]
[Total 5]
END OF PAPER
""".strip().splitlines()

REPORT = """
Some general remarks about marks available.
Solutions for Widgets
Q1
A widget is small and
round. [1]
It is made of metal. [1]
It can be bought singly or
in boxes of ten, which is cheaper per
widget. [2]
It lasts for years.
[1]
[Marks available 5, maximum 4]
[Total 4]
Commentary:
Most candidates did well. (ii) was not relevant here.
Q2
(i)
Raw materials [½]
Wages [½]
Rent
[½]
Energy [½] Transport [½]
[Marks available 2½, maximum 2]
(ii)
The firm could: (i) buy in bulk, or
(ii) renegotiate its lease. [1]
It could automate. [1½]
Shared overheads could be cut. [1]
[Marks available 3½, maximum 3]
[Total 5]
Commentary:
Part (ii) was answered poorly.
""".strip().splitlines()


@pytest.fixture
def parsed():
    questions = parse_question_paper(PAPER)
    structure = {q.number: [p.label for p in q.parts] for q in questions}
    return questions, parse_report(REPORT, structure)


@pytest.mark.parametrize("text, value", [("2", 2), ("½", 0.5), ("1½", 1.5), ("1 ½", 1.5), ("4.5", 4.5), ("1/2", 0.5), ("x", None)])
def test_parse_marks(text, value):
    assert parse_marks(text) == value


def test_question_paper_structure(parsed):
    questions, _ = parsed
    assert [(q.number, [p.label for p in q.parts]) for q in questions] == [(1, [None]), (2, ["(i)", "(ii)"])]
    assert questions[0].parts[0].marks == 4 and questions[0].parts[0].text == "Describe the main features of a widget."
    assert [p.marks for p in questions[1].parts] == [2, 3]
    assert questions[1].stem == "A firm makes widgets and sprockets in one factory."
    assert questions[1].parts[1].text.startswith("Discuss how the firm could reduce those costs.")
    assert questions[1].total == 5


def test_numbers_in_the_text_do_not_start_a_new_question():
    lines = ["1 First question about", "3 widgets and", "10 April 2020 deliveries. [2]", "2 Second question. [3]"]
    questions = parse_question_paper(lines)
    assert [q.number for q in questions] == [1, 2]


def test_multi_line_marking_points_are_joined(parsed):
    _, report = parsed
    q1 = report[0]
    assert [p.text for p in q1.points] == [
        "A widget is small and round.",
        "It is made of metal.",
        "It can be bought singly or in boxes of ten, which is cheaper per widget.",
        "It lasts for years.",
    ]
    assert [p.lines for p in q1.points] == [2, 1, 3, 2]       # the last mark sat on its own line
    assert [p.marks for p in q1.points] == [1, 1, 2, 1]


def test_marks_available_and_maximum_are_captured(parsed):
    _, report = parsed
    assert [(p.question, p.label, p.marks_available, p.maximum, p.closed) for p in report] == [
        (1, None, 5, 4, True), (2, "(i)", 2.5, 2, True), (2, "(ii)", 3.5, 3, True),
    ]
    assert all(p.extracted_total == p.marks_available for p in report)


def test_two_points_on_one_line_are_split(parsed):
    _, report = parsed
    assert [p.text for p in report[1].points] == ["Raw materials", "Wages", "Rent", "Energy", "Transport"]


def test_a_label_inside_a_solution_is_text_not_a_new_part(parsed):
    _, report = parsed
    assert len(report) == 3
    assert report[2].points[0].text == "The firm could: (i) buy in bulk, or (ii) renegotiate its lease."


def test_commentary_is_not_read_as_marking_points(parsed):
    _, report = parsed
    assert not any("candidates" in p.text or "poorly" in p.text for part in report for p in part.points)


def test_part_without_a_closing_line_is_left_unclosed_and_the_next_part_still_starts():
    lines = ["Solutions for X", "Q2", "(i)", "Raw materials [½]", "(ii)", "It could automate. [1]", "[Marks available 1, maximum 1]"]
    report = parse_report(lines, {2: ["(i)", "(ii)"]})
    assert [(p.label, p.closed, len(p.points)) for p in report] == [("(i)", False, 1), ("(ii)", True, 1)]


def test_closing_line_sharing_a_line_with_the_last_point():
    lines = ["Solutions for X", "Q1", "It is round. [1] [Marks available1, maximum 1]"]
    (part,) = parse_report(lines, {1: [None]})
    assert part.closed and part.marks_available == 1 and len(part.points) == 1


def test_repeated_and_conflicting_available_figures():
    same = parse_report(["Q1", "Point. [1]", "[Marks available 1, 1, Maximum 1]"], {1: [None]})[0]
    assert same.marks_available == 1 and not same.ambiguous_available
    differ = parse_report(["Q1", "Point. [1]", "[Marks available 1½, 1, Maximum 1]"], {1: [None]})[0]
    assert differ.marks_available is None and differ.ambiguous_available


def test_special_rules_are_recorded_with_their_wording_masked():
    (part,) = parse_report(["Q1", "Any sensible widget fact [½ each, max 2]", "[Marks available 2, maximum 2]"], {1: [None]})
    assert part.rules == ["½ each, max 2"] and part.points == []
    assert mask_rule("Max 2 for secret words") == "max 2 for … …"


def test_running_headers_are_removed_but_structure_lines_are_kept():
    pages = [["Widget Exam - Report - page 1", "Commentary:", "body one", "[½]"],
             ["Widget Exam - Report - page 2", "Commentary:", "body two", "[½]"],
             ["Widget Exam - Report - page 3", "Commentary:", "body three", "[½]"]]
    lines = strip_running_lines(pages)
    assert "Widget Exam - Report - page 2" not in lines
    assert lines.count("Commentary:") == 3 and lines.count("[½]") == 3 and "body two" in lines


# ── Reconciliation, holding and promotion ────────────────────────────────────

META = {"year": 2020, "sitting": "April", "paper_number": 1, "question_paper": "paper", "examiners_report": "report"}


def fake_extractor(report_lines=REPORT):
    return lambda path: PAPER if path == "paper" else report_lines


def test_ids():
    assert paper_id(2024, "September", 2) == "cp1-2024-09-p2"
    assert part_id("cp1-2024-09-p2", 3, "(ii)") == "cp1-2024-09-p2-q03-ii"
    assert part_id("cp1-2024-09-p2", 11, None) == "cp1-2024-09-p2-q11"


def test_clean_paper_imports_every_part(tmp_path):
    paper, results = import_paper(META, tmp_path, extractor=fake_extractor())
    assert paper == "cp1-2020-04-p1" and [r.status for r in results] == ["imported"] * 3
    questions = {q.question_id: q for q in load_questions("local", tmp_path)}
    q = questions["cp1-2020-04-p1-q02-ii"]
    assert q.question_type == "unclassified"
    assert q.max_marks == 3 and q.marks_available == 3.5
    assert sum(p.marks for p in q.marking_points) == q.marks_available
    assert q.context == "A firm makes widgets and sprockets in one factory."
    assert q.source == {"paper": "cp1-2020-04-p1", "question": 2, "part": "(ii)", "paper_total": 5}
    assert not list((tmp_path / "data" / "local" / "review" / "held").glob("*.json"))
    assert not (tmp_path / "data" / "public").exists()


def broken_report():
    """Q1 loses a mark; Q2(i) has a different maximum from the paper; Q2(ii) has a special rule."""
    lines = list(REPORT)
    lines.remove("It is made of metal. [1]")
    lines[lines.index("[Marks available 2½, maximum 2]")] = "[Marks available 2½, maximum 3]"
    lines[lines.index("It could automate. [1½]")] = "It could automate. [½ each, max 1½]"
    return lines


def test_parts_that_fail_a_check_are_held_not_imported(tmp_path):
    _, results = import_paper(META, tmp_path, extractor=fake_extractor(broken_report()))
    by_id = {r.question_id: r for r in results}
    assert [r.status for r in results] == ["held"] * 3
    assert "points add up to 4 but marks available is 5 (difference -1)" in by_id["cp1-2020-04-p1-q01"].reasons[0]
    assert any("report maximum 3 differs from the paper's 2 marks" in r for r in by_id["cp1-2020-04-p1-q02-i"].reasons)
    assert any("special marking rule" in r and "[½ each, max 1½]" in r for r in by_id["cp1-2020-04-p1-q02-ii"].reasons)
    assert load_questions("local", tmp_path) == []
    held = json.loads((tmp_path / "data" / "local" / "review" / "held" / "cp1-2020-04-p1-q01.json").read_text())
    assert held["accept_as_is"] is False and held["question"]["question_id"] == "cp1-2020-04-p1-q01"


def test_missing_solution_is_held():
    questions = parse_question_paper(PAPER)
    results = reconcile("p", META, questions, [])
    assert all(r.reasons == ["no solution found in the report"] for r in results)


def test_review_report_lists_mismatches_with_ids_and_numbers_only(tmp_path, capsys, monkeypatch):
    (tmp_path / "data" / "local").mkdir(parents=True)
    (tmp_path / "data" / "local" / "import_manifest.json").write_text(json.dumps({"papers": [META]}))
    monkeypatch.setattr(import_papers, "import_paper",
                        lambda entry, root, overwrite: import_paper(entry, root, overwrite, extractor=fake_extractor(broken_report())))
    assert import_papers.main(["--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "cp1-2020-04-p1: 3 part(s), 0 imported, 3 held, 0 already imported" in out
    report = (tmp_path / "data" / "local" / "review" / "import_report.md").read_text()
    assert "| cp1-2020-04-p1-q01 | held | 4 | 4 | 5 | 4 | 3 | points add up to 4 but marks available is 5" in report
    for text in (out, report):
        assert "widget" not in text.lower() and "automate" not in text.lower()


def test_promote_after_fixing_the_draft_or_accepting_it(tmp_path):
    import_paper(META, tmp_path, extractor=fake_extractor(broken_report()))
    held = tmp_path / "data" / "local" / "review" / "held"

    promoted, still = promote(tmp_path)
    assert promoted == [] and len(still) == 3

    fix = held / "cp1-2020-04-p1-q01.json"                       # put the missing point back
    data = json.loads(fix.read_text())
    data["question"]["marking_points"].append({"id": "p4", "description": "It is made of metal.", "marks": 1, "alternatives": []})
    fix.write_text(json.dumps(data))
    accept = held / "cp1-2020-04-p1-q02-i.json"                  # the draft is right; the report's figure is not
    data = json.loads(accept.read_text())
    data["accept_as_is"] = True
    accept.write_text(json.dumps(data))
    promoted, still = promote(tmp_path)                        # accepted, but its maximum is still wrong
    assert promoted == ["cp1-2020-04-p1-q01"] and "not a valid question file" in still["cp1-2020-04-p1-q02-i"]
    data["question"]["max_marks"] = 2                          # the paper's figure is the right one
    accept.write_text(json.dumps(data))

    promoted, still = promote(tmp_path)
    assert promoted == ["cp1-2020-04-p1-q02-i"]
    assert list(still) == ["cp1-2020-04-p1-q02-ii"]
    assert {q.question_id for q in load_questions("local", tmp_path)} == {"cp1-2020-04-p1-q01", "cp1-2020-04-p1-q02-i"}
    assert not fix.exists() and not accept.exists()


def test_reimport_does_not_overwrite_an_imported_question(tmp_path):
    import_paper(META, tmp_path, extractor=fake_extractor())
    path = tmp_path / "data" / "local" / "questions" / "cp1-2020-04-p1-q01.json"
    data = json.loads(path.read_text())
    data["question_type"] = "bookwork"                          # an approved type
    path.write_text(json.dumps(data))
    _, results = import_paper(META, tmp_path, extractor=fake_extractor())
    assert [r.status for r in results] == ["exists"] * 3
    assert json.loads(path.read_text())["question_type"] == "bookwork"


def test_missing_manifest_is_a_clear_error(tmp_path, capsys):
    assert import_papers.main(["--root", str(tmp_path)]) == 2
    assert "no manifest" in capsys.readouterr().err


def test_short_marked_lines_are_not_dropped_as_fragments():
    from marker.pdf_text import _remove_orphan_lines

    lines = ["Wages and salary costs [½]", "Salary costs [½]", "[½]", "the long line about widgets and sprockets", "and sprockets"]
    kept = _remove_orphan_lines(lines)
    assert kept[:3] == lines[:3]            # marked lines survive, including a mark on its own line
    assert "and sprockets" not in kept      # an unmarked fragment of the line above is still dropped
