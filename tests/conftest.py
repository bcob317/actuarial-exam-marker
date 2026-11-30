import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (REPO_ROOT, REPO_ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

FIXTURES = REPO_ROOT / "tests" / "fixtures"   # three example questions with sample answers; not evaluation data

from marker.config import Config  # noqa: E402
from marker.schema import Question  # noqa: E402


@pytest.fixture
def question() -> Question:
    """Three points worth 3.5 in total, capped at 2."""
    return Question.model_validate(
        {
            "question_id": "t-1",
            "question_type": "bookwork",
            "question_text": "Outline why an insurer holds capital.",
            "max_marks": 2,
            "marking_points": [
                {"id": "p1", "description": "To absorb unexpected losses.", "marks": 0.5},
                {"id": "p2", "description": "To meet regulatory solvency requirements.", "marks": 1},
                {"id": "p3", "description": "To give policyholders confidence.", "marks": 2},
            ],
        }
    )


ANSWER = "Capital absorbs unexpected losses. The regulator requires it. Customers trust a well funded insurer."


@pytest.fixture
def answer() -> str:
    return ANSWER


@pytest.fixture
def cfg() -> Config:
    return Config(
        kind="anthropic",
        model="claude-haiku-5-5",
        effort="medium",
        samples=3,
        max_tokens=16000,
        batch=False,
        pricing={"claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125}},
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    """A scratch repo root holding a copy of the example questions in tests/fixtures under both data modes."""
    import shutil

    for mode in ("public", "local"):
        target = tmp_path / "data" / mode / "questions"
        target.mkdir(parents=True)
        for path in sorted((FIXTURES / "data" / "public" / "questions").glob("*.json")):
            shutil.copy(path, target / path.name)
    return tmp_path
