"""The local marking page: what it saves, and what it must never show."""
import csv
import json
import threading
import urllib.error
import urllib.request

import pytest

from marker import prefill_marks
from marker.marking_page import PAGE, MarkingSession, SheetError, make_handler, open_session, serve
from marker.review_doc import build_review
from marker.schema import load_questions
from tests.conftest import FIXTURES


@pytest.fixture
def folder(repo, tmp_path):
    """A review folder: draft questions, two answers, a pre-filled sheet, and files the page must not expose."""
    base = tmp_path / "review"
    (base / "questions").mkdir(parents=True)
    (base / "answers").mkdir()
    for name in ("pub-002.json", "pub-003.json"):
        (base / "questions" / name).write_text((repo / "data" / "public" / "questions" / name).read_text())
    (base / "answers" / "x1.md").write_text("v = 1/1.05\nPV = 2,859")
    (base / "answers" / "y1.md").write_text("- no data\n- anti-selection")
    (base / "answer_design_key.json").write_text(json.dumps({"answers": [{"answer_id": "x1", "design": "SECRET-TRAP-LABEL"}]}))
    (base / "compare_report.md").write_text("MARKER-OUTPUT marker gave 2")
    sheet = base / "marks_sheet.csv"
    common = ["--out", str(sheet), "--questions-dir", str(base / "questions"), "--data", "public"]
    prefill_marks.main(["--question", "pub-003", "--answers", "x1", *common])
    prefill_marks.main(["--question", "pub-002", "--answers", "y1", "--append", *common])
    return base


def rows(sheet):
    with open(sheet, newline="") as f:
        return list(csv.DictReader(f))


def test_session_lists_answers_in_sheet_order(folder):
    s = open_session(folder / "marks_sheet.csv")
    view = s.overview()
    assert view["marker"] == "ben"
    assert [(a["answer_id"], a["question_id"], a["total"], a["done"]) for a in view["answers"]] == [
        ("x1", "pub-003", 0, False), ("y1", "pub-002", 0, False)]


def test_answer_view_has_the_question_scheme_and_answer_only(folder):
    view = open_session(folder / "marks_sheet.csv").answer("x1")
    assert view["text"].startswith("v = 1/1.05") and view["question"]["id"] == "pub-003"
    assert [p["id"] for p in view["points"]] == ["p1", "p2", "p3"]
    assert view["points"][0]["steps"] == [0, 0.5, 1.0] and view["points"][1]["formula"]
    assert set(view) == {"answer_id", "position", "count", "question", "text", "points", "total_only", "raw_total", "total", "done"}


def test_a_click_is_saved_straight_to_the_sheet(folder):
    sheet = folder / "marks_sheet.csv"
    s = open_session(sheet)
    assert s.set_mark("x1", "p1", marks=1) == {"raw_total": 1, "total": 1}
    s.set_mark("x1", "p3", marks=0.5, comment="  follow-through,\nfrom own factor ")
    saved = {(r["answer_id"], r["point_id"]): r for r in rows(sheet)}
    assert saved[("x1", "p1")]["marks_awarded"] == "1"
    assert saved[("x1", "p3")]["marks_awarded"] == "0.5" and saved[("x1", "p3")]["comment"] == "follow-through, from own factor"
    assert saved[("y1", "p1")]["marks_awarded"] == "0"            # other answers untouched
    assert list(rows(sheet)[0]) == ["question_id", "answer_id", "point_id", "marks_awarded", "max_marks", "marker", "comment"]
    assert open_session(sheet).answer("x1")["points"][0]["awarded"] == 1     # survives a restart


def test_total_is_capped_at_the_question_maximum(folder):
    s = open_session(folder / "marks_sheet.csv")
    for point in s.answer("y1")["points"]:
        result = s.set_mark("y1", point["id"], marks=point["marks"])
    assert result == {"raw_total": 6, "total": 4}


@pytest.mark.parametrize("point, marks", [("p1", 1.5), ("p1", 0.25), ("p1", -1), ("p9", 1), ("", 1)])
def test_invalid_marks_and_points_are_refused_and_nothing_is_written(folder, point, marks):
    sheet = folder / "marks_sheet.csv"
    before = sheet.read_text()
    with pytest.raises(SheetError):
        open_session(sheet).set_mark("x1", point, marks=marks)
    assert sheet.read_text() == before


def test_half_mark_point_offers_only_zero_and_half(folder):
    view = open_session(folder / "marks_sheet.csv").answer("y1")
    assert view["points"][0]["marks"] == 0.5 and view["points"][0]["steps"] == [0, 0.5]


def test_done_flags_are_kept_beside_the_sheet_and_do_not_change_it(folder):
    sheet = folder / "marks_sheet.csv"
    before = sheet.read_text()
    s = open_session(sheet)
    assert s.set_done("x1", True) == {"done": True, "done_count": 1}
    assert sheet.read_text() == before
    assert open_session(sheet).overview()["answers"][0]["done"] is True
    assert s.set_done("x1", False)["done_count"] == 0


def test_second_round_marker_sees_only_their_own_rows(folder):
    sheet = folder / "marks_sheet.csv"
    first = open_session(sheet)
    first.set_mark("x1", "p1", marks=1)
    prefill_marks.main(["--question", "pub-003", "--answers", "x1", "--marker", "ben_r2", "--append",
                        "--out", str(sheet), "--questions-dir", str(folder / "questions"), "--data", "public"])
    with pytest.raises(SheetError, match="several markers"):
        open_session(sheet)
    second = open_session(sheet, marker="ben_r2")
    assert second.answer("x1")["points"][0]["awarded"] == 0       # the first round's mark is not shown
    second.set_mark("x1", "p1", marks=0.5)
    marks = {(r["marker"], r["point_id"]): r["marks_awarded"] for r in rows(sheet) if r["answer_id"] == "x1"}
    assert marks[("ben", "p1")] == "1" and marks[("ben_r2", "p1")] == "0.5"


def test_missing_answer_file_or_question_is_a_clear_error(folder):
    (folder / "answers" / "y1.md").unlink()
    with pytest.raises(SheetError, match="no answer file"):
        open_session(folder / "marks_sheet.csv")


# ── Over HTTP ────────────────────────────────────────────────────────────────

@pytest.fixture
def site(folder):
    server = serve(open_session(folder / "marks_sheet.csv"), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", folder
    server.shutdown()
    server.server_close()


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read().decode()


def post(url, body, token=None):
    headers = {"Content-Type": "application/json", **({"X-Token": token} if token else {})}
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def token_from(page):
    return page.split('const TOKEN = "')[1].split('"')[0]


def test_page_loads_and_saves_a_mark_over_http(site):
    base, folder = site
    status, page = get(base + "/")
    assert status == 200 and "Marking points" in page
    status, body = post(base + "/api/mark", {"answer_id": "x1", "point_id": "p2", "marks": 1}, token_from(page))
    assert status == 200 and body == {"raw_total": 1, "total": 1}
    assert {(r["answer_id"], r["point_id"]): r["marks_awarded"] for r in rows(folder / "marks_sheet.csv")}[("x1", "p2")] == "1"


def test_writes_need_the_page_token(site):
    base, folder = site
    before = (folder / "marks_sheet.csv").read_text()
    assert post(base + "/api/mark", {"answer_id": "x1", "point_id": "p1", "marks": 1})[0] == 403
    assert post(base + "/api/mark", {"answer_id": "x1", "point_id": "p1", "marks": 1}, "wrong")[0] == 403
    assert (folder / "marks_sheet.csv").read_text() == before


@pytest.mark.parametrize("path", [
    "/answer_design_key.json", "/../answer_design_key.json", "/compare_report.md", "/marks_sheet.csv",
    "/api/answer?id=../answer_design_key", "/api/answer?id=answer_design_key", "/static/x", "/api/key",
])
def test_no_route_serves_the_design_key_or_any_other_file(site, path):
    base, _ = site
    try:
        _, body = get(base + path)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        assert e.code in (400, 404)
    assert "SECRET-TRAP-LABEL" not in body and "MARKER-OUTPUT" not in body


def test_nothing_the_page_returns_contains_the_key_or_marker_output(site):
    base, _ = site
    seen = get(base + "/")[1] + get(base + "/api/overview")[1]
    for answer_id in ("x1", "y1"):
        seen += get(base + "/api/answer?id=" + answer_id)[1]
    assert "SECRET-TRAP-LABEL" not in seen and "MARKER-OUTPUT" not in seen and "design" not in seen.lower().replace("designed", "")


def test_page_source_makes_no_outside_requests():
    assert "http://" not in PAGE and "https://" not in PAGE and "<script src" not in PAGE and "<link" not in PAGE


# ── REVIEW.md ────────────────────────────────────────────────────────────────

def test_review_document_shows_questions_and_points_but_no_answers():
    questions = load_questions("public", FIXTURES)
    text = build_review(questions)
    calc = next(q for q in questions if q.question_type == "calculation")
    assert f"## {calc.question_id}:" in text and f"**Maximum:** {calc.max_marks:g}." in text
    assert "1. [1] " in text and "formula `1000 * p2`" in text and "value `2723.25`" in text
    assert "Also accept:" in text
    for q in questions:
        for a in q.sample_answers:
            assert a.text not in text and a.answer_id not in text


def test_questions_only_document_has_no_marking_points_or_answers():
    from marker.review_doc import build_questions_only

    questions = load_questions("public", FIXTURES)
    text = build_questions_only(questions)
    for q in questions:
        assert q.question_text in text and f"[{q.max_marks:g}]" in text
        assert (q.context or "") in text
        assert not any(p.description in text for p in q.marking_points)
        assert not any(a.text in text for a in q.sample_answers)
    assert "Marks available" not in text and "formula" not in text
