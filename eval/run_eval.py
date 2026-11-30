"""Phase 3 evaluation: compare marking setups with the human marks on the test split.

    python -m eval.run_eval setups                      setup comparison on the development model
    python -m eval.run_eval models --estimate           cost estimate for the model comparison
    python -m eval.run_eval models --submit --models claude-sonnet-5-5 claude-opus-5-5
    python -m eval.run_eval models --collect            wait for the batches, then score them
    python -m eval.run_eval report                      rebuild the tables and charts from saved results

Model responses are cached in results/cache/, so every step can be rerun for free.
Only the test split is scored. Calibration examples come from the train split.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from marker import REPO_ROOT
from marker.compare import calibration_pool
from marker.config import Config, load_config, with_overrides
from marker.marks import MarkedAnswer, list_sets, is_correction_set, load_corrections, load_marked_set, primary_marker
from marker.prompts import PROMPT_VERSION
from marker.schema import data_dir
from marker.validate import BASIS_FOLLOW_THROUGH, FLAG_FOLLOW_THROUGH_REJECTED, FLAG_FOLLOW_THROUGH_UNVERIFIED

from .arms import (
    BATCH_INDEX_BASE, HOLISTIC_VERSION, OldMatcher, OldMatcherUnavailable, SingleRun,
    holistic_runs, median_of, rubric_requests, rubric_runs,
)
from .llm import Responses

EVAL_DIR = REPO_ROOT / "results" / "eval"
MARKS_SET = "human"
WORKERS = 6

# Each setup adds one thing to the one before it. `runs` is how many independent
# runs are made; a single-run setup is scored on its first run and the others
# measure run-to-run spread.
SETUPS = [
    {"key": "old_embed", "label": "Old matcher: embeddings only", "kind": "old", "llm": False, "runs": 1},
    {"key": "old_llm", "label": "Old matcher: embeddings + LLM check", "kind": "old", "llm": True, "runs": 1},
    {"key": "holistic_blind", "label": "Holistic prompt, no scheme", "kind": "holistic", "scheme": False, "runs": 3},
    {"key": "holistic", "label": "Holistic prompt with scheme (baseline)", "kind": "holistic", "scheme": True, "runs": 3},
    {"key": "rubric", "label": "Rubric marking", "kind": "rubric", "calibration": 0, "extras": False, "runs": 3},
    {"key": "calibration", "label": "+ calibration example", "kind": "rubric", "calibration": 1, "extras": False, "runs": 3},
    {"key": "extras", "label": "+ extra credit", "kind": "rubric", "calibration": 1, "extras": True, "runs": 9},
    {"key": "median3", "label": "+ median of 3 runs", "kind": "rubric", "calibration": 1, "extras": True, "runs": 9, "median": 3},
]


def setup_by_key(key: str) -> dict:
    return next(s for s in SETUPS if s["key"] == key)


def corrections() -> dict:
    """Corrected marks by answer id, from every correction round for the evaluation set."""
    out = {}
    for name in list_sets("public"):
        if is_correction_set(name, "public") == MARKS_SET:
            out.update(load_corrections(name, "public"))
    return out


def load_test_set(cfg: Config) -> tuple[list[MarkedAnswer], dict, str, dict[str, str]]:
    answers = load_marked_set(MARKS_SET, "public")
    marker = primary_marker(answers)
    pool = calibration_pool(answers, marker)
    index = json.loads((data_dir("public") / "answers_index.json").read_text(encoding="utf-8"))
    sources = {a["answer_id"]: a["source"] for a in index["answers"]}
    test = sorted((a for a in answers if a.split == "test"), key=lambda a: a.answer_id)
    return test, pool, marker, sources


def setup_cfg(cfg: Config, setup: dict) -> Config:
    if setup["kind"] != "rubric":
        return cfg
    return with_overrides(cfg, calibration_examples=setup["calibration"], extra_points=setup["extras"])


# ── Turning runs into saved records ──────────────────────────────────────────

def _follow_through(run: SingleRun, human_points: dict[str, float]) -> list[dict]:
    """Follow-through events in one rubric run: awards (verified or not) and rejected claims."""
    events = []
    if run.result is None:
        return events
    for p in run.result.points:
        if p.marks > 0 and p.basis == BASIS_FOLLOW_THROUGH:
            kind = "unverified" if FLAG_FOLLOW_THROUGH_UNVERIFIED in p.flags else "verified"
        elif FLAG_FOLLOW_THROUGH_REJECTED in p.flags:
            kind = "rejected"
        else:
            continue
        events.append({"point": p.point_id, "kind": kind, "marker": p.marks, "human": human_points[p.point_id]})
    return events


def _run_record(run: SingleRun, human_points: dict[str, float], detail: bool) -> dict:
    record = {"total": run.total, "points": run.points, "cost": run.cost, "calls": run.calls, "error": run.error,
              "input_tokens": run.usage.input_tokens + run.usage.cache_read_input_tokens + run.usage.cache_creation_input_tokens,
              "output_tokens": run.usage.output_tokens}
    if run.result is not None:
        record["follow_through"] = _follow_through(run, human_points)
        record["extra_marks"] = run.result.extra_marks
        if detail:
            record["detail"] = [
                {"point": p.point_id, "marks": p.marks, "evidence": p.evidence, "reason": p.reason, "flags": p.flags, "basis": p.basis}
                for p in run.result.points
            ]
            record["extras"] = [e.to_dict() for e in run.result.extras]
    return record


def answer_record(answer: MarkedAnswer, setup: dict, runs: list[SingleRun], marker: str) -> dict:
    """What is saved for one answer under one setup: the scored mark, and the totals that measure spread."""
    human = answer.markings[marker].points
    group = setup.get("median")
    if group:
        medians = [median_of(answer.question, runs[i:i + group]) for i in range(0, len(runs) - group + 1, group)]
        final, spread_runs = medians[0], medians if len(medians) > 1 else runs   # one median: fall back to its single runs
    else:
        final, spread_runs = runs[0], runs[:3]
    return {
        "final": _run_record(final, human, detail=True),
        "spread_totals": [r.total for r in spread_runs if r.total is not None],
        "spread_of": "medians" if group and len(spread_runs) != len(runs) else "single runs",
        "single_runs": [_run_record(r, human, detail=False) for r in runs],
    }


# ── Running a setup ──────────────────────────────────────────────────────────

def run_setup(setup: dict, cfg: Config, test: list[MarkedAnswer], pool: dict, marker: str,
              responses: Responses, old: OldMatcher | None, index_base: int = 0) -> dict[str, dict]:
    scfg = setup_cfg(cfg, setup)

    def one(answer: MarkedAnswer) -> tuple[str, dict]:
        if setup["kind"] == "rubric":
            runs = rubric_runs(answer, scfg, responses, setup["runs"], pool.get(answer.question.question_id, []), index_base)
        elif setup["kind"] == "holistic":
            runs = holistic_runs(answer, scfg, responses, setup["runs"], setup["scheme"])
        else:
            runs = [old.run(answer, scfg, responses if setup["llm"] else None)]
        return answer.answer_id, answer_record(answer, setup, runs, marker)

    with ThreadPoolExecutor(max_workers=1 if setup["kind"] == "old" and not setup["llm"] else WORKERS) as pool_:
        return dict(pool_.map(one, test))


def answers_meta(test: list[MarkedAnswer], marker: str, sources: dict[str, str]) -> list[dict]:
    """The human marks for each test answer: the original round, and the correction where there is one."""
    fixed = corrections()
    out = []
    for a in test:
        record = {
            "answer_id": a.answer_id, "question_id": a.question.question_id, "question_type": a.question.question_type,
            "source": sources.get(a.answer_id, "unknown"), "max_marks": a.question.max_marks,
            "human_total": a.markings[marker].total, "human_points": a.markings[marker].points,
        }
        if a.answer_id in fixed:
            c = fixed[a.answer_id]
            record["corrected"] = {"marker": c.marker, "total": c.total, "points": c.points}
        out.append(record)
    return out


def meta(cfg: Config, model: str, marker: str, n: int) -> dict:
    return {
        "model": model, "effort": cfg.effort, "prompt_version": PROMPT_VERSION, "holistic_version": HOLISTIC_VERSION,
        "marks_set": MARKS_SET, "ground_truth_marker": marker, "split": "test", "split_seed": cfg.split_seed,
        "test_answers": n, "bootstrap_seed": cfg.split_seed, "bootstrap_resamples": 2000,
        "written": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def cmd_setups(args) -> int:
    cfg = load_config(model=args.model)
    test, pool, marker, sources = load_test_set(cfg)
    responses = Responses(live=not args.cached_only)
    try:
        old = OldMatcher()
        old_note = ""
    except OldMatcherUnavailable as exc:
        old, old_note = None, str(exc)
    out = {"meta": meta(cfg, cfg.model, marker, len(test)), "answers": answers_meta(test, marker, sources), "setups": []}
    out["meta"]["old_matcher"] = old_note or f"ran with thresholds {old.high} and {old.mid}"
    for setup in SETUPS:
        if setup["kind"] == "old" and old is None:
            print(f"skipped {setup['key']}: {old_note}")
            continue
        per_answer = run_setup(setup, cfg, test, pool, marker, responses, old)
        failed = sum(1 for r in per_answer.values() if r["final"]["total"] is None)
        cost = sum(r["final"]["cost"] for r in per_answer.values())
        print(f"{setup['key']:<16} answers {len(per_answer)}  failed {failed}  cost of scored runs ${cost:.4f}")
        out["setups"].append({**setup, "per_answer": per_answer})
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    path = EVAL_DIR / f"setups_{cfg.model}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {path.relative_to(REPO_ROOT)}")
    return 0


# ── Model comparison through the Batches API ─────────────────────────────────

def model_requests(setup: dict, cfg: Config, test: list[MarkedAnswer], pool: dict) -> list[tuple[dict, int]]:
    scfg = setup_cfg(cfg, setup)
    runs = setup.get("median") or 1
    wanted = []
    if setup["kind"] != "rubric":
        raise SystemExit("the model comparison runs a rubric setup")
    for a in test:
        wanted += rubric_requests(a, scfg, runs, pool.get(a.question.question_id, []), BATCH_INDEX_BASE)
    return wanted


def cmd_models(args) -> int:
    base = load_config()
    setup = dict(setup_by_key(args.setup))
    setup["runs"] = setup.get("median") or 1     # the comparison scores one mark per answer per model
    test, pool, marker, sources = load_test_set(base)
    responses = Responses(live=not args.cached_only)

    if args.estimate:
        reference = json.loads((EVAL_DIR / f"setups_{base.model}.json").read_text(encoding="utf-8"))
        ref = next(s for s in reference["setups"] if s["key"] == args.setup)
        runs = [r for a in ref["per_answer"].values() for r in a["single_runs"] if r["total"] is not None]
        n_calls = len(model_requests(setup, base, test, pool))
        in_tok = statistics.fmean(r["input_tokens"] / max(r["calls"], 1) for r in runs)
        out_tok = statistics.fmean(r["output_tokens"] / max(r["calls"], 1) for r in runs)
        print(f"Setup {args.setup}: {n_calls} requests per model ({len(test)} answers x {setup['runs']} run(s)).")
        print(f"Measured on {base.model}: {in_tok:.0f} input and {out_tok:.0f} output tokens per request.")
        for model in args.models:
            price = base.pricing[model]
            for factor, label in ((1, "same output as the development model"), (3, "three times the output (more reasoning)")):
                cost = n_calls * (in_tok * price["input"] + out_tok * factor * price["output"]) / 1e6 * base.batch_discount
                print(f"  {model:<20} ${cost:.2f} if {label}")
        return 0

    if args.submit:
        for model in args.models:
            cfg = with_overrides(base, model=model, batch=True)
            batch_id = responses.submit_batch(model_requests(setup, cfg, test, pool), f"{args.setup} on {model}")
            print(f"{model}: {'submitted batch ' + batch_id if batch_id else 'everything is already cached'}")
        return 0

    if args.collect:
        for batch_id, counts in responses.collect_batches().items():
            print(f"batch {batch_id}: {counts}")

    out = {"meta": meta(base, "several", marker, len(test)), "setup": setup["key"], "setup_label": setup["label"],
           "answers": answers_meta(test, marker, sources), "models": []}
    for model in args.models:
        cfg = with_overrides(base, model=model, batch=True)
        if not all(responses.has(p, i) for p, i in model_requests(setup, cfg, test, pool)):
            print(f"{model}: responses are not all cached yet; skipped")
            continue
        per_answer = run_setup(setup, cfg, test, pool, marker, responses, None, BATCH_INDEX_BASE)
        flat = [r for a in per_answer.values() for r in a["single_runs"]]
        print(f"{model:<20} failed {sum(1 for a in per_answer.values() if a['final']['total'] is None)}  "
              f"cost ${sum(a['final']['cost'] for a in per_answer.values()):.4f}  calls {sum(r['calls'] for r in flat)}")
        out["models"].append({"model": model, **setup, "per_answer": per_answer})
    path = EVAL_DIR / "models.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {path.relative_to(REPO_ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m eval.run_eval", description="Evaluate the marker against human marks.")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setups", help="compare the setups on one model with direct calls")
    s.add_argument("--model", help="default: judge.model in config.toml")
    s.add_argument("--cached-only", action="store_true", help="never call the model; fail on anything not cached")
    m = sub.add_parser("models", help="compare one setup across models through the Batches API")
    m.add_argument("--setup", default="median3")
    m.add_argument("--models", nargs="+", default=["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"])
    m.add_argument("--estimate", action="store_true", help="print a cost estimate and stop")
    m.add_argument("--submit", action="store_true", help="submit batches for anything not cached, then stop")
    m.add_argument("--collect", action="store_true", help="wait for pending batches before scoring")
    m.add_argument("--cached-only", action="store_true")
    sub.add_parser("report", help="rebuild the tables and charts from saved results")
    args = p.parse_args(argv)

    if args.command == "report":
        from .report import build_all
        return build_all()
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
    if args.command == "setups":
        return cmd_setups(args)
    return cmd_models(args)


if __name__ == "__main__":
    sys.exit(main())
