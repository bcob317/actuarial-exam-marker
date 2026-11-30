"""Prompt regression check: has a prompt change moved any answer's mark?

    python -m marker.regress             rerun the sample set N times and compare with the baseline
    python -m marker.regress --accept    make the last run the new baseline, without calling the API

Every answer in the set is marked N times. The median and the spread of those
N run totals are compared with the stored baseline, and any answer where either
has changed is reported in results/prompt_regression.md.

The baseline records the prompt it was made with. tests/test_prompt_baseline.py
fails whenever the current prompt differs from it, which is the reminder to
run this after changing a prompt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import REPO_ROOT
from .config import Config, ConfigError, load_config, with_overrides
from .judge import Judge, make_judge
from .marks import SAMPLES_SET, load_marked_set
from .pipeline import MarkingError, mark_answer
from .prompts import PROMPT_VERSION, format_marks, prompt_fingerprint
from .schema import DataError, Question

DEFAULT_RUNS = 10
MAX_PARALLEL_ANSWERS = 8


class RegressError(ValueError):
    pass


# The default regression set is the three example questions and their sample answers
# in tests/fixtures. They are small, cover every question type, and are not evaluation data.
REGRESSION_DATA = REPO_ROOT / "tests" / "fixtures"


def _results_dir(mode: str, root: Path | None) -> Path:
    base = (root or REPO_ROOT) / "results"
    return base / "local" if mode == "local" else base


def _suffix(set_name: str) -> str:
    return "" if set_name == SAMPLES_SET else f"_{set_name}"


def baseline_path(set_name: str = SAMPLES_SET, mode: str = "public", root: Path | None = None) -> Path:
    return _results_dir(mode, root) / f"prompt_baseline{_suffix(set_name)}.json"


def candidate_path(set_name: str = SAMPLES_SET, mode: str = "public", root: Path | None = None) -> Path:
    return _results_dir(mode, root) / f"prompt_candidate{_suffix(set_name)}.json"


def report_path(set_name: str = SAMPLES_SET, mode: str = "public", root: Path | None = None) -> Path:
    return _results_dir(mode, root) / f"prompt_regression{_suffix(set_name)}.md"


def question_hash(question: Question) -> str:
    """Changes when a question or its marking scheme changes, so that is not mistaken for a prompt effect."""
    scheme = question.model_dump(exclude={"sample_answers"})
    return hashlib.sha256(json.dumps(scheme, sort_keys=True).encode()).hexdigest()[:12]


def take_snapshot(set_name: str, mode: str, cfg: Config, runs: int, judge: Judge, root: Path | None = None) -> dict:
    """Mark every answer in the set `runs` times and record the run totals."""
    data_root = root or (REGRESSION_DATA if set_name == SAMPLES_SET and mode == "public" else None)
    answers = sorted(load_marked_set(set_name, mode, data_root), key=lambda a: a.answer_id)
    if not answers:
        raise RegressError(f"set {set_name!r} has no answers")
    run_cfg = with_overrides(cfg, samples=runs, batch=False)

    def one(answer) -> tuple[str, dict, float | None]:
        entry = {"question_id": answer.question.question_id, "question_hash": question_hash(answer.question)}
        try:
            result = mark_answer(answer.question, answer.text, judge, run_cfg, answer.answer_id)
        except MarkingError as exc:
            return answer.answer_id, {**entry, "run_totals": [], "median": None, "spread": None, "failed_runs": runs, "error": str(exc)}, 0.0
        totals = result.run_totals
        return answer.answer_id, {
            **entry,
            "run_totals": totals,
            "median": statistics.median(totals),
            "spread": round(statistics.pstdev(totals), 4) if len(totals) > 1 else 0.0,
            "failed_runs": runs - len(totals),
        }, result.cost_usd

    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_ANSWERS, len(answers))) as pool:
        done = list(pool.map(one, answers))
    costs = [c for _, _, c in done]
    return {
        "set": set_name,
        "data": mode,
        "prompt_version": PROMPT_VERSION,
        "prompt_fingerprint": prompt_fingerprint(),
        "model": cfg.model if cfg.kind == "anthropic" else "stub",
        "effort": cfg.effort,
        "runs": runs,
        "features": {
            "evidence_required": cfg.evidence_required,
            "extra_points": cfg.extra_points,
            "calibration_examples": cfg.calibration_examples,
        },
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cost_usd": None if any(c is None for c in costs) else round(sum(costs), 4),
        "answers": {answer_id: entry for answer_id, entry, _ in done},
    }


def comparable(baseline: dict, candidate: dict) -> list[str]:
    """Reasons two snapshots cannot be compared like for like. Empty when they can."""
    reasons = []
    for key in ("model", "effort", "runs", "features"):
        if baseline.get(key) != candidate.get(key):
            reasons.append(f"{key}: baseline {baseline.get(key)!r}, now {candidate.get(key)!r}")
    return reasons


def find_changes(baseline: dict, candidate: dict) -> dict:
    """Answers whose median or spread changed, plus answers added, removed or with a changed scheme."""
    old, new = baseline["answers"], candidate["answers"]
    changed = []
    scheme_changed = []
    for answer_id in sorted(set(old) & set(new)):
        a, b = old[answer_id], new[answer_id]
        if a.get("question_hash") != b.get("question_hash"):
            scheme_changed.append(answer_id)
        median_changed = a["median"] != b["median"]
        spread_changed = a["spread"] != b["spread"]
        if median_changed or spread_changed:
            changed.append({
                "answer_id": answer_id,
                "question_id": b["question_id"],
                "median": (a["median"], b["median"]),
                "spread": (a["spread"], b["spread"]),
                "run_totals": (a["run_totals"], b["run_totals"]),
                "median_changed": median_changed,
                "spread_changed": spread_changed,
                "scheme_changed": answer_id in scheme_changed,
            })
    return {
        "changed": changed,
        "unchanged": len(set(old) & set(new)) - len(changed),
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "scheme_changed": scheme_changed,
    }


def _distribution(totals: list[float]) -> str:
    if not totals:
        return "all runs failed"
    return ", ".join(f"{format_marks(mark)} ×{count}" for mark, count in sorted(Counter(totals).items()))


def _num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:g}"


def build_report(baseline: dict, candidate: dict, changes: dict) -> str:
    same_prompt = baseline["prompt_fingerprint"] == candidate["prompt_fingerprint"]
    lines = [
        "# Prompt regression check",
        "",
        f"Baseline: prompt `{baseline['prompt_version']}` ({baseline['prompt_fingerprint']}), {baseline['created']}.",
        f"Now: prompt `{candidate['prompt_version']}` ({candidate['prompt_fingerprint']}), {candidate['created']}.",
        f"Set `{candidate['set']}` in `data/{candidate['data']}`. Judge {candidate['model']}, effort {candidate['effort']}, "
        f"{candidate['runs']} runs per answer.",
        "",
    ]
    if same_prompt:
        lines += ["The prompt is the same as the baseline's, so any change below is run-to-run variation, not a prompt effect.", ""]
    moved = [c for c in changes["changed"] if c["median_changed"]]
    lines += [
        f"**{len(changes['changed'])} answer(s) changed, {changes['unchanged']} did not.** "
        f"The median moved for {len(moved)}; the rest changed in spread only.",
        "",
    ]
    if changes["changed"]:
        lines += [
            "| Answer | Question | Median before | Median now | Spread before | Spread now | Run totals before | Run totals now |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for c in sorted(changes["changed"], key=lambda c: (not c["median_changed"], c["answer_id"])):
            note = " (scheme also changed)" if c["scheme_changed"] else ""
            lines.append(
                f"| {c['answer_id']}{note} | {c['question_id']} | {_num(c['median'][0])} | {_num(c['median'][1])} "
                f"| {_num(c['spread'][0])} | {_num(c['spread'][1])} | {_distribution(c['run_totals'][0])} | {_distribution(c['run_totals'][1])} |"
            )
        lines.append("")
    if changes["scheme_changed"]:
        lines += [f"The question or marking scheme changed since the baseline for: {', '.join(changes['scheme_changed'])}. "
                  "A change in those marks may come from the scheme rather than the prompt.", ""]
    if changes["added"]:
        lines += [f"New since the baseline, so not compared: {', '.join(changes['added'])}.", ""]
    if changes["removed"]:
        lines += [f"In the baseline but no longer in the set: {', '.join(changes['removed'])}.", ""]
    failed = [a for a, e in candidate["answers"].items() if e.get("failed_runs")]
    if failed:
        lines += [f"Runs failed for: {', '.join(sorted(failed))}.", ""]
    return "\n".join(lines).rstrip() + "\n"


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def accept(set_name: str, mode: str, root: Path | None = None) -> dict:
    """Promote the last run to be the baseline. Refuses if the prompt has changed since that run."""
    path = candidate_path(set_name, mode, root)
    if not path.exists():
        raise RegressError("there is no run waiting to be accepted; run the check first")
    candidate = json.loads(path.read_text(encoding="utf-8"))
    if candidate["prompt_fingerprint"] != prompt_fingerprint():
        raise RegressError("the prompt has changed since the last run, so that run cannot be accepted; run the check again")
    _write(baseline_path(set_name, mode, root), candidate)
    path.unlink()
    return candidate


def run_check(
    set_name: str, mode: str, cfg: Config, runs: int, judge: Judge, root: Path | None = None
) -> tuple[str, dict | None, dict]:
    """Take a snapshot and compare it with the baseline.

    Returns (status, changes, snapshot). Status is "first" when there was no
    baseline, "clean" when nothing changed (the baseline moves forward), or
    "changed" when something did (the run is kept for --accept).
    """
    base_path = baseline_path(set_name, mode, root)
    baseline = json.loads(base_path.read_text(encoding="utf-8")) if base_path.exists() else None
    snapshot = take_snapshot(set_name, mode, cfg, runs, judge, root)
    if baseline is None:
        _write(base_path, snapshot)
        return "first", None, snapshot

    reasons = comparable(baseline, snapshot)
    if reasons:
        raise RegressError(
            "this run cannot be compared with the baseline because the settings differ (" + "; ".join(reasons) + "). "
            "Use the baseline's settings, or delete the baseline file to start a new one."
        )
    changes = find_changes(baseline, snapshot)
    report = report_path(set_name, mode, root)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(build_report(baseline, snapshot, changes), encoding="utf-8")
    if changes["changed"]:
        _write(candidate_path(set_name, mode, root), snapshot)
        return "changed", changes, snapshot
    _write(base_path, snapshot)
    candidate_path(set_name, mode, root).unlink(missing_ok=True)
    return "clean", changes, snapshot


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m marker.regress", description="Check whether a prompt change moved any marks.")
    p.add_argument("--runs", type=int, default=DEFAULT_RUNS, help=f"times to mark each answer (default {DEFAULT_RUNS})")
    p.add_argument("--marks", default=SAMPLES_SET, help=f"which set of answers to use (default {SAMPLES_SET!r})")
    p.add_argument("--data", choices=["public", "local"], default="public")
    p.add_argument("--accept", action="store_true", help="make the last run the new baseline; makes no API calls")
    p.add_argument("--judge", choices=["anthropic", "stub"])
    p.add_argument("--model")
    p.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    def shown(path: Path) -> Path:
        try:
            return path.relative_to(args.root or REPO_ROOT)
        except ValueError:
            return path

    try:
        if args.accept:
            snapshot = accept(args.marks, args.data, args.root)
            print(f"Baseline is now prompt {snapshot['prompt_version']} ({snapshot['prompt_fingerprint']}).")
            return 0
        if args.runs < 2:
            raise RegressError("--runs must be at least 2 to measure a spread")
        cfg = load_config(kind=args.judge, model=args.model)
        if cfg.kind == "anthropic":
            from dotenv import load_dotenv

            load_dotenv(REPO_ROOT / ".env")
        judge = make_judge(cfg.kind, cfg.model, cfg.effort, cfg.max_tokens)
        status, changes, snapshot = run_check(args.marks, args.data, cfg, args.runs, judge, args.root)
    except (RegressError, ConfigError, DataError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    cost = "unknown" if snapshot["cost_usd"] is None else f"${snapshot['cost_usd']:.4f}"
    print(f"Marked {len(snapshot['answers'])} answer(s) {snapshot['runs']} times each with prompt {snapshot['prompt_version']}. Cost: {cost}.")
    if status == "first":
        print(f"No baseline existed, so this run is now the baseline: {shown(baseline_path(args.marks, args.data, args.root))}")
        return 0
    report = shown(report_path(args.marks, args.data, args.root))
    if status == "clean":
        print(f"No answer changed in median or spread. Baseline updated. Report: {report}")
        return 0
    moved = sum(c["median_changed"] for c in changes["changed"])
    print(f"{len(changes['changed'])} answer(s) changed ({moved} in median). Report: {report}")
    print("If the changes are acceptable, run: python -m marker.regress --accept")
    return 1


if __name__ == "__main__":
    sys.exit(main())
