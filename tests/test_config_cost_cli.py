import json

import pytest

from marker import mark
from marker.config import ConfigError, load_config, with_overrides
from marker.cost import cost_usd, log_run
from marker.judge import Usage
from marker.prompts import build_user_content, render_question_block
from tests.conftest import FIXTURES


def test_default_config_is_the_development_model():
    cfg = load_config()
    assert cfg.model == "claude-haiku-5-5"
    assert cfg.samples == 3
    assert not cfg.batch


def test_final_profile_switches_to_opus_and_batches():
    cfg = load_config(profile="final")
    assert cfg.model == "claude-opus-5-5"
    assert cfg.batch


def test_unknown_profile_is_an_error():
    with pytest.raises(ConfigError):
        load_config(profile="nope")


def test_overrides_ignore_none():
    assert load_config(model=None, samples=1).samples == 1


def test_invalid_effort_is_rejected(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[judge]\nkind="stub"\nmodel="m"\neffort="extreme"\nsamples=1\nmax_tokens=100\n')
    with pytest.raises(ConfigError):
        load_config(path)


def test_every_model_named_in_config_has_a_price():
    for profile in (None, "final"):
        cfg = load_config(profile=profile)
        assert cfg.model in cfg.pricing


def test_cost_counts_all_four_token_kinds(cfg):
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000, cache_creation_input_tokens=1_000_000, cache_read_input_tokens=1_000_000)
    assert cost_usd(usage, cfg) == pytest.approx(0.10 + 0.50 + 0.125 + 0.01)


def test_batch_halves_the_cost(cfg):
    usage = Usage(input_tokens=1_000_000)
    assert cost_usd(usage, with_overrides(cfg, batch=True)) == pytest.approx(0.05)


def test_cost_is_unknown_for_an_unpriced_model(cfg):
    assert cost_usd(Usage(input_tokens=10), with_overrides(cfg, model="some-other-model")) is None


def test_log_run_appends_json_lines(tmp_path):
    path = tmp_path / "results" / "runs.jsonl"
    log_run({"question_id": "q1"}, path)
    log_run({"question_id": "q2"}, path)
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["question_id"] for r in rows] == ["q1", "q2"]
    assert "timestamp" in rows[0]


def test_prompt_puts_the_stable_block_first_and_the_answer_last(question, answer):
    content = build_user_content(question, answer)
    assert "cache_control" in content[0] and "cache_control" not in content[1]
    assert answer in content[1]["text"] and answer not in content[0]["text"]


def test_rubric_block_lists_every_point_and_the_maximum(question):
    block = render_question_block(question)
    assert all(f'id="{p.id}"' in block for p in question.marking_points)
    assert 'max_marks="2"' in block


def test_cli_runs_end_to_end_on_sample_answers_with_the_stub(capsys):
    assert mark.main(["--judge", "stub", "--no-log", "--root", str(FIXTURES)]) == 0
    out = capsys.readouterr().out
    assert "pub-001 / pub-001-a1" in out
    assert "Marked 7 answer(s), 0 failed" in out


def test_cli_marks_an_answer_file(tmp_path, capsys):
    answer_file = tmp_path / "mine.md"
    answer_file.write_text("- To limit exposure to a single very large claim.")
    assert mark.main(["--judge", "stub", "--no-log", "--question", "pub-001", "--answer-file", str(answer_file), "--json", "--root", str(FIXTURES)]) == 0
    result = json.loads(capsys.readouterr().out)[0]
    assert result["answer_id"] == "mine" and result["marks"] <= 3


def test_cli_rejects_an_unknown_question(capsys):
    assert mark.main(["--judge", "stub", "--no-log", "--question", "nope"]) == 2
