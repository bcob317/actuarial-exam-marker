import json

import pytest
from pydantic import ValidationError

from marker.schema import DataError, Question, allowed_marks, floor_to_half, load_questions


def _question(**changes) -> dict:
    base = {
        "question_id": "q",
        "question_type": "application",
        "question_text": "Discuss.",
        "max_marks": 1,
        "marking_points": [
            {"id": "p1", "description": "A", "marks": 0.5},
            {"id": "p2", "description": "B", "marks": 1},
        ],
    }
    base.update(changes)
    return base


def test_allowed_marks_half_point_is_binary():
    assert allowed_marks(0.5) == [0, 0.5]


def test_allowed_marks_larger_point_has_half_steps():
    assert allowed_marks(1.5) == [0, 0.5, 1.0, 1.5]


def test_floor_to_half():
    assert floor_to_half(0.9) == 0.5
    assert floor_to_half(1.0) == 1.0
    assert floor_to_half(0.4) == 0.0


def test_valid_question_loads():
    q = Question.model_validate(_question())
    assert q.point("p2").marks == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"max_marks": 0.75},
        {"max_marks": 5},  # more than the points add up to
        {"question_type": "essay"},
        {"marking_points": []},
        {"marking_points": [{"id": "p1", "description": "A", "marks": 0.3}]},
        {"marking_points": [{"id": "p1", "description": "A", "marks": 1}, {"id": "p1", "description": "B", "marks": 1}]},
        {"unexpected_field": 1},
    ],
)
def test_invalid_questions_are_rejected(changes):
    with pytest.raises(ValidationError):
        Question.model_validate(_question(**changes))


@pytest.mark.parametrize(
    "human_marks",
    [
        {"p1": 0.5},                 # missing p2
        {"p1": 0.5, "p2": 1, "p9": 0},  # unknown point
        {"p1": 0.5, "p2": 1.5},      # more than the point is worth
        {"p1": 0.25, "p2": 0},       # not a half step
    ],
)
def test_invalid_human_marks_are_rejected(human_marks):
    answer = {"answer_id": "a1", "text": "x", "marker": "ben", "human_marks": human_marks}
    with pytest.raises(ValidationError):
        Question.model_validate(_question(sample_answers=[answer]))


def test_human_total_is_capped():
    answer = {"answer_id": "a1", "text": "x", "marker": "ben", "human_marks": {"p1": 0.5, "p2": 1}}
    q = Question.model_validate(_question(sample_answers=[answer]))
    assert q.human_total(q.sample_answers[0]) == 1


def test_public_data_loads_and_covers_every_question_type():
    questions = load_questions("public")
    assert len(questions) >= 2
    assert {q.question_type for q in questions} == {"bookwork", "application", "calculation"}


def test_duplicate_question_ids_across_files_are_rejected(tmp_path):
    folder = tmp_path / "data" / "public" / "questions"
    folder.mkdir(parents=True)
    for name in ("a.json", "b.json"):
        (folder / name).write_text(json.dumps(_question()))
    with pytest.raises(DataError, match="duplicate question ids"):
        load_questions("public", root=tmp_path)


def test_bad_file_error_names_the_file(tmp_path):
    folder = tmp_path / "data" / "public" / "questions"
    folder.mkdir(parents=True)
    (folder / "broken.json").write_text("{not json")
    with pytest.raises(DataError, match="broken.json"):
        load_questions("public", root=tmp_path)
