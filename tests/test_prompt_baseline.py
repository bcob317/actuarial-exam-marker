"""Fails when the prompt has changed since the regression baseline was taken.

To fix: bump PROMPT_VERSION in marker/prompts.py, run `python -m marker.regress`,
read results/prompt_regression.md, and run `python -m marker.regress --accept`
if the changes are acceptable.
"""
import json
from pathlib import Path

import pytest

from marker.prompts import PROMPT_VERSION, prompt_fingerprint
from marker.regress import baseline_path

HOW_TO_FIX = "Run `python -m marker.regress`, review results/prompt_regression.md, then `python -m marker.regress --accept`."


@pytest.fixture
def baseline() -> dict:
    path: Path = baseline_path()
    if not path.exists():
        pytest.fail(f"No prompt regression baseline at {path}. {HOW_TO_FIX}")
    return json.loads(path.read_text())


def test_prompt_has_not_changed_since_the_baseline(baseline):
    assert baseline["prompt_fingerprint"] == prompt_fingerprint(), (
        f"The prompt text has changed since the baseline ({baseline['prompt_version']}). "
        f"Bump PROMPT_VERSION if you have not, then: {HOW_TO_FIX}"
    )


def test_prompt_version_matches_the_baseline(baseline):
    assert baseline["prompt_version"] == PROMPT_VERSION, (
        f"PROMPT_VERSION is {PROMPT_VERSION} but the baseline was taken with {baseline['prompt_version']}. {HOW_TO_FIX}"
    )


def test_fingerprint_changes_when_the_prompt_text_changes(monkeypatch):
    from marker import prompts

    before = prompt_fingerprint()
    monkeypatch.setattr(prompts, "SYSTEM_PROMPT", prompts.SYSTEM_PROMPT + " ")
    assert prompt_fingerprint() != before
