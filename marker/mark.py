"""Command line entry point.

    python -m marker.mark                         mark every sample answer in data/public
    python -m marker.mark --judge stub            the same, offline, with the stub judge
    python -m marker.mark --question pub-101      only that question's sample answers
    python -m marker.mark --question pub-101 --answer-file my_answer.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import REPO_ROOT
from .config import ConfigError, load_config, with_overrides
from .cost import log_run
from .judge import make_judge
from .pipeline import MarkingError, MarkResult, mark_answer
from .prompts import format_marks
from .schema import DataError, Question, load_questions


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m marker.mark", description="Mark exam answers against a rubric.")
    p.add_argument("--data", choices=["public", "local"], default="public", help="which data folder to read")
    p.add_argument("--question", help="question id; default is every question")
    p.add_argument("--answer-file", type=Path, help="mark this file instead of the stored sample answers")
    p.add_argument("--judge", choices=["anthropic", "stub"], help="override judge.kind from config.toml")
    p.add_argument("--model", help="override judge.model")
    p.add_argument("--samples", type=int, help="override judge.samples")
    p.add_argument("--profile", help="apply a [profiles.<name>] section from config.toml")
    p.add_argument("--json", action="store_true", help="print full results as JSON")
    p.add_argument("--no-log", action="store_true", help="do not append to results/runs.jsonl")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)  # for tests: a different repo root
    return p.parse_args(argv)


def _print_result(question: Question, result: MarkResult, human_total: float | None) -> None:
    label = result.answer_id or "answer"
    human = f"   human {format_marks(human_total)}" if human_total is not None else ""
    print(f"\n{question.question_id} / {label}: {format_marks(result.marks)} / {format_marks(result.max_marks)}{human}")
    for outcome in result.points:
        point = question.point(outcome.point_id)
        flags = f"  [{', '.join(outcome.flags)}]" if outcome.flags else ""
        basis = " (follow-through)" if outcome.marks > 0 and outcome.basis == "follow_through" else ""
        print(f"  {outcome.point_id:<6} {format_marks(outcome.marks):>4} / {format_marks(point.marks):<4} {outcome.verdict}{basis}{flags}")
    if result.capped:
        print(f"  capped from {format_marks(result.raw_total)} to the maximum")
    if len(result.run_totals) > 1:
        totals = ", ".join(format_marks(t) for t in result.run_totals)
        print(f"  runs: {totals} (spread {result.run_spread:.2f})")
    if result.review_flags:
        print(f"  confidence {result.confidence}; review: {', '.join(result.review_flags)}")
    for error in result.errors:
        print(f"  error: {error}")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        cfg = load_config(profile=args.profile, kind=args.judge, model=args.model, samples=args.samples)
        questions = load_questions(args.data, args.root)
    except (ConfigError, DataError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.question:
        questions = [q for q in questions if q.question_id == args.question]
        if not questions:
            print(f"error: no question {args.question!r} in data/{args.data}/questions", file=sys.stderr)
            return 2
    if args.answer_file and not args.question:
        print("error: --answer-file needs --question", file=sys.stderr)
        return 2
    if cfg.batch:
        print("note: batch submission arrives with the evaluation harness; sending requests directly.", file=sys.stderr)
        cfg = with_overrides(cfg, batch=False)

    if cfg.kind == "anthropic":
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / ".env")
    judge = make_judge(cfg.kind, cfg.model, cfg.effort, cfg.max_tokens)

    jobs: list[tuple[Question, str | None, str, float | None]] = []
    for q in questions:
        if args.answer_file:
            jobs.append((q, args.answer_file.stem, args.answer_file.read_text(encoding="utf-8"), None))
        else:
            jobs.extend((q, a.answer_id, a.text, q.human_total(a)) for a in q.sample_answers)
    if not jobs:
        print("Nothing to mark: no sample answers found.", file=sys.stderr)
        return 2

    results, failed, total_cost, cost_known = [], 0, 0.0, True
    for question, answer_id, text, human_total in jobs:
        try:
            result = mark_answer(question, text, judge, cfg, answer_id=answer_id)
        except MarkingError as exc:
            failed += 1
            print(f"\n{question.question_id} / {answer_id}: FAILED\n  {exc}", file=sys.stderr)
            continue
        results.append(result)
        if result.cost_usd is None:
            cost_known = False
        else:
            total_cost += result.cost_usd
        if not args.no_log:
            log_run({"data": args.data, **result.log_record()})
        if not args.json:
            _print_result(question, result, human_total)

    if args.json:
        print(json.dumps([r.to_dict() for r in results], indent=2))
    else:
        tokens_in = sum(r.usage.input_tokens + r.usage.cache_read_input_tokens + r.usage.cache_creation_input_tokens for r in results)
        tokens_out = sum(r.usage.output_tokens for r in results)
        cost = f"${total_cost:.4f}" if cost_known else "unknown (no price for this model in config.toml)"
        judge_name = cfg.model if cfg.kind == "anthropic" else "stub (offline heuristic, marks are not meaningful)"
        print(f"\nMarked {len(results)} answer(s), {failed} failed. Judge: {judge_name}, samples: {cfg.samples}.")
        print(f"Tokens: {tokens_in} in, {tokens_out} out. Cost: {cost}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
