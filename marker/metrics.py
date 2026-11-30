"""Agreement metrics between the marker and human marks, and between two human rounds."""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field


@dataclass
class EvalRecord:
    """One answer: the human's marks and the marker's marks."""

    answer_id: str
    question_id: str
    question_type: str
    max_marks: float
    human_total: float
    marker_total: float
    human_points: dict[str, float] | None = None   # None when the human gave only a total
    marker_points: dict[str, float] = field(default_factory=dict)
    run_totals: list[float] = field(default_factory=list)

    @property
    def error(self) -> float:
        return self.marker_total - self.human_total


def _ranks(values: list[float]) -> list[float]:
    """Ranks starting at 1, with tied values sharing their average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Spearman rank correlation, or None when it is undefined (under 2 pairs, or no variation)."""
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sxx * syy) ** 0.5


def _mae(errors: list[float]) -> float | None:
    return statistics.fmean(abs(e) for e in errors) if errors else None


def point_confusion(pairs: list[tuple[dict[str, float], dict[str, float]]]) -> dict:
    """Per-point counts, treating a point as awarded when it earned any marks.

    Each pair is (reference marks, compared marks) keyed by point id.
    """
    tp = fp = fn = tn = exact = total = 0
    for reference, compared in pairs:
        for point_id, ref in reference.items():
            got = compared.get(point_id, 0.0)
            total += 1
            exact += got == ref
            if got > 0 and ref > 0:
                tp += 1
            elif got > 0:
                fp += 1
            elif ref > 0:
                fn += 1
            else:
                tn += 1
    return {
        "points": total,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "exact_agreement": exact / total if total else None,
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
    }


def summarise(records: list[EvalRecord]) -> dict:
    """All the evaluation metrics for a set of answers."""
    errors = [r.error for r in records]
    by_type: dict[str, list[float]] = {}
    for r in records:
        by_type.setdefault(r.question_type, []).append(r.error)
    with_points = [r for r in records if r.human_points is not None]
    spreads = [statistics.pstdev(r.run_totals) for r in records if len(r.run_totals) > 1]
    return {
        "answers": len(records),
        "mae": _mae(errors),
        "mae_by_type": {t: _mae(e) for t, e in sorted(by_type.items())},
        "answers_by_type": {t: len(e) for t, e in sorted(by_type.items())},
        "bias": statistics.fmean(errors) if errors else None,
        "within_1": sum(abs(e) <= 1 for e in errors) / len(errors) if errors else None,
        "spearman": spearman([r.human_total for r in records], [r.marker_total for r in records]),
        "answers_with_point_marks": len(with_points),
        "point": point_confusion([(r.human_points, r.marker_points) for r in with_points]),
        "run_spread": statistics.fmean(spreads) if spreads else None,
    }


def human_agreement(pairs: list[tuple[float, float, dict[str, float] | None, dict[str, float] | None]]) -> dict:
    """How closely two rounds of human marking agree: the ceiling for the marker.

    Each pair is (first total, second total, first per-point marks, second per-point marks).
    """
    diffs = [second - first for first, second, _, _ in pairs]
    pointed = [(p1, p2) for _, _, p1, p2 in pairs if p1 is not None and p2 is not None]
    return {
        "answers": len(pairs),
        "mae": _mae(diffs),
        "bias": statistics.fmean(diffs) if diffs else None,
        "within_1": sum(abs(d) <= 1 for d in diffs) / len(diffs) if diffs else None,
        "spearman": spearman([p[0] for p in pairs], [p[1] for p in pairs]),
        "answers_with_point_marks": len(pointed),
        "point": point_confusion(pointed),
    }


# ── Bootstrap confidence intervals ───────────────────────────────────────────

METRICS = ("mae", "bias", "within_1", "spearman", "precision", "recall", "exact_agreement")


def metric_values(records: list[EvalRecord]) -> dict[str, float | None]:
    """The headline metrics as one flat dict."""
    s = summarise(records)
    return {
        "mae": s["mae"], "bias": s["bias"], "within_1": s["within_1"], "spearman": s["spearman"],
        "precision": s["point"]["precision"], "recall": s["point"]["recall"],
        "exact_agreement": s["point"]["exact_agreement"],
    }


def _percentile(sorted_values: list[float], q: float) -> float:
    position = q * (len(sorted_values) - 1)
    low = int(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def bootstrap_intervals(
    records: list[EvalRecord], resamples: int = 2000, seed: int = 0, level: float = 0.95
) -> dict[str, tuple[float, float] | None]:
    """Percentile bootstrap interval for each metric, resampling whole answers with replacement.

    A metric that is undefined on a resample (for example Spearman when every
    resampled mark is the same) is left out of that resample. None means the
    metric is undefined on the data itself.
    """
    import random

    if not records:
        return {m: None for m in METRICS}
    rng = random.Random(seed)
    observed = metric_values(records)
    draws: dict[str, list[float]] = {m: [] for m in METRICS}
    n = len(records)
    for _ in range(resamples):
        sample = [records[rng.randrange(n)] for _ in range(n)]
        for m, value in metric_values(sample).items():
            if value is not None:
                draws[m].append(value)
    tail = (1 - level) / 2
    out: dict[str, tuple[float, float] | None] = {}
    for m in METRICS:
        values = sorted(draws[m])
        out[m] = (_percentile(values, tail), _percentile(values, 1 - tail)) if observed[m] is not None and values else None
    return out


def paired_mae_difference(
    a: list[EvalRecord], b: list[EvalRecord], resamples: int = 2000, seed: int = 0, level: float = 0.95
) -> tuple[float, tuple[float, float]] | None:
    """MAE of `b` minus MAE of `a` on the same answers, with a paired bootstrap interval.

    Negative means `b` is closer to the human marks. The same answers are drawn
    for both, so the interval reflects the difference, not each setup's own noise.
    """
    import random

    by_id = {r.answer_id: r for r in a}
    pairs = [(by_id[r.answer_id], r) for r in b if r.answer_id in by_id]
    if not pairs:
        return None
    rng = random.Random(seed)
    n = len(pairs)
    observed = statistics.fmean(abs(y.error) - abs(x.error) for x, y in pairs)
    draws = []
    for _ in range(resamples):
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        draws.append(statistics.fmean(abs(y.error) - abs(x.error) for x, y in sample))
    draws.sort()
    tail = (1 - level) / 2
    return observed, (_percentile(draws, tail), _percentile(draws, 1 - tail))


# ── Formatting ───────────────────────────────────────────────────────────────

def fmt(value: float | None, digits: int = 2, percent: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.0f}%" if percent else f"{value:.{digits}f}"


def summary_table(summary: dict, ceiling: dict | None = None) -> str:
    """Markdown table of the metrics, with the human re-mark ceiling beside them when available."""
    head = "| Metric | Marker vs human |" + (" Human round 2 vs round 1 |" if ceiling else "")
    rule = "|---|---|" + ("---|" if ceiling else "")

    def row(label: str, a: str, b: str = "") -> str:
        return f"| {label} | {a} |" + (f" {b} |" if ceiling else "")

    c = ceiling or {}
    cp = c.get("point", {})
    p = summary["point"]
    lines = [
        head, rule,
        row("Answers", str(summary["answers"]), str(c.get("answers", ""))),
        row("Mean absolute error (marks)", fmt(summary["mae"]), fmt(c.get("mae"))),
    ]
    for qtype, value in summary["mae_by_type"].items():
        lines.append(row(f"Mean absolute error, {qtype} ({summary['answers_by_type'][qtype]})", fmt(value)))
    lines += [
        row("Bias: mean signed error (positive is lenient)", fmt(summary["bias"]), fmt(c.get("bias"))),
        row("Within 1 mark", fmt(summary["within_1"], percent=True), fmt(c.get("within_1"), percent=True)),
        row("Spearman correlation", fmt(summary["spearman"]), fmt(c.get("spearman"))),
        row("Answers with per-point marks", str(summary["answers_with_point_marks"]), str(c.get("answers_with_point_marks", ""))),
        row("Per-point precision", fmt(p["precision"], percent=True), fmt(cp.get("precision"), percent=True)),
        row("Per-point recall", fmt(p["recall"], percent=True), fmt(cp.get("recall"), percent=True)),
        row("Per-point exact agreement", fmt(p["exact_agreement"], percent=True), fmt(cp.get("exact_agreement"), percent=True)),
        row("Run-to-run spread (mean SD of run totals)", fmt(summary["run_spread"])),
    ]
    return "\n".join(lines)
