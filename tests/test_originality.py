"""The originality check, on invented text."""
import json

from marker import originality
from marker.originality import Corpus, check, local_texts, words

LOCAL = "The widget factory on the north shore makes four thousand sprockets every single working day of the year."


def test_words_ignore_case_and_punctuation():
    assert words("The Firm's costs: 2,600 (approx.) - ½ each") == ["the", "firm's", "costs", "2", "600", "approx", "½", "each"]


def test_longest_shared_run_is_found_and_located():
    corpus = Corpus([LOCAL])
    length, position = corpus.longest_overlap("We think it makes four thousand sprockets every single working week, roughly.")
    assert (length, position) == (7, 3)
    assert corpus.longest_overlap("Nothing in common here at all")[0] <= 1


def test_runs_do_not_join_across_separate_reference_texts():
    corpus = Corpus(["alpha beta gamma", "delta epsilon zeta"])
    assert corpus.longest_overlap("alpha beta gamma delta epsilon zeta")[0] == 3


def _setup(tmp_path, public_point):
    local = tmp_path / "data" / "local" / "questions"
    local.mkdir(parents=True)
    (local / "q.json").write_text(json.dumps({"question_text": "Describe it.", "context": LOCAL,
                                                "marking_points": [{"description": "Sprockets are round and shiny objects."}]}))
    held = tmp_path / "data" / "local" / "review" / "held"
    held.mkdir(parents=True)
    (held / "h.json").write_text(json.dumps({"question": {"question_text": "A held question about cogs and gears turning slowly."}}))
    public = tmp_path / "review"
    (public / "questions").mkdir(parents=True)
    (public / "answers").mkdir()
    (public / "questions" / "pub-1.json").write_text(json.dumps({
        "question_id": "pub-1", "question_text": "Outline something new.", "context": None,
        "marking_points": [{"description": public_point, "alternatives": []}]}))
    (public / "answers" / "pub-1-a1.md").write_text("an answer of my own")
    return public


def test_reference_text_includes_imported_and_held_questions(tmp_path):
    _setup(tmp_path, "x")
    texts = local_texts(tmp_path, include_pdfs=False)
    assert LOCAL in texts and any("cogs and gears" in t for t in texts) and any("round and shiny" in t for t in texts)


def test_check_reports_each_public_item_with_its_largest_overlap(tmp_path):
    public = _setup(tmp_path, "It makes four thousand sprockets every single working day of the year, they say.")
    results = check(public, Corpus(local_texts(tmp_path, include_pdfs=False)))
    by_id = {r["id"]: r for r in results}
    assert by_id["pub-1"]["overlap"] == 11 and by_id["pub-1"]["kind"] == "question and scheme"
    assert by_id["pub-1-a1"]["overlap"] <= 2


def test_cli_prints_ids_and_numbers_only_and_fails_over_the_limit(tmp_path, capsys):
    public = _setup(tmp_path, "It makes four thousand sprockets every single working day of the year, they say.")
    assert originality.main(["--dir", str(public), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "pub-1" in out and "OVER LIMIT" in out and "Over the limit: 1." in out
    assert "sprockets" not in out and "widget" not in out
    assert originality.main(["--dir", str(public), "--root", str(tmp_path), "--limit", "11"]) == 0


def test_no_reference_text_is_an_error(tmp_path, capsys):
    (tmp_path / "data" / "local").mkdir(parents=True)
    assert originality.main(["--dir", str(tmp_path), "--root", str(tmp_path)]) == 2
