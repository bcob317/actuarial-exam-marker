"""Builds the evaluation tables and charts from the saved results in results/eval/.

    python -m eval.run_eval report

Writes results/eval_results.md and the charts in results/charts/. Nothing here
calls a model.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from marker import REPO_ROOT
from marker.metrics import METRICS, EvalRecord, bootstrap_intervals, metric_values, paired_mae_difference

EVAL_DIR = REPO_ROOT / "results" / "eval"
RESULTS_MD = REPO_ROOT / "results" / "eval_results.md"
CHART_DIR = REPO_ROOT / "results" / "charts"

METRIC_LABELS = {
    "mae": "MAE", "bias": "Bias", "within_1": "Within 1", "spearman": "Spearman",
    "precision": "Point precision", "recall": "Point recall", "exact_agreement": "Point agreement",
}
PERCENT = {"within_1", "precision", "recall", "exact_agreement"}
TYPES = ("bookwork", "application", "calculation")
SOURCES = ("ai_generated", "human")


# ── Records and metrics ──────────────────────────────────────────────────────

def records_for(answers: list[dict], per_answer: dict[str, dict], has_points: bool) -> tuple[list[EvalRecord], int]:
    """EvalRecords for the answers a setup produced a mark for, and how many it failed on."""
    records, failed = [], 0
    for a in answers:
        r = per_answer[a["answer_id"]]
        if r["final"]["total"] is None:
            failed += 1
            continue
        records.append(EvalRecord(
            answer_id=a["answer_id"], question_id=a["question_id"], question_type=a["question_type"],
            max_marks=a["max_marks"], human_total=a["human_total"], marker_total=r["final"]["total"],
            human_points=a["human_points"] if has_points else None,
            marker_points=r["final"]["points"] or {}, run_totals=r["spread_totals"],
        ))
    return records, failed


def measure(records: list[EvalRecord], seed: int, resamples: int) -> dict:
    spreads = [statistics.pstdev(r.run_totals) for r in records if len(r.run_totals) > 1]
    return {
        "n": len(records),
        "values": metric_values(records) if records else {m: None for m in METRICS},
        "intervals": bootstrap_intervals(records, resamples, seed),
        "spread": statistics.fmean(spreads) if spreads else None,
    }


def analyse(answers: list[dict], entry: dict, seed: int, resamples: int) -> dict:
    """Every metric for one setup: overall, by question type and by answer source."""
    has_points = entry["kind"] != "holistic"
    records, failed = records_for(answers, entry["per_answer"], has_points)
    source = {a["answer_id"]: a["source"] for a in answers}
    finals = [entry["per_answer"][a["answer_id"]]["final"] for a in answers]
    marks = sum(a["max_marks"] for a in answers)
    cost = sum(f["cost"] for f in finals)
    return {
        "records": records, "failed": failed,
        "overall": measure(records, seed, resamples),
        "by_type": {t: measure([r for r in records if r.question_type == t], seed, resamples) for t in TYPES},
        "by_source": {s: measure([r for r in records if source[r.answer_id] == s], seed, resamples) for s in SOURCES},
        "cost": cost, "cost_per_answer": cost / len(answers), "cost_per_100_marks": cost / marks * 100,
        "calls": sum(f["calls"] for f in finals),
        "input_tokens": sum(f["input_tokens"] for f in finals), "output_tokens": sum(f["output_tokens"] for f in finals),
    }


def follow_through_counts(entry: dict, answers: list[dict]) -> dict:
    """Follow-through events over every single run of a setup, and how often the human gave the point marks."""
    human = {a["answer_id"]: a["human_points"] for a in answers}
    counts = {k: {"n": 0, "human_awarded": 0, "same_mark": 0} for k in ("verified", "unverified", "rejected")}
    runs = 0
    for answer_id, record in entry["per_answer"].items():
        for run in record["single_runs"]:
            if "follow_through" not in run:
                continue
            runs += 1
            for e in run["follow_through"]:
                given = human[answer_id][e["point"]]
                c = counts[e["kind"]]
                c["n"] += 1
                c["human_awarded"] += given > 0
                c["same_mark"] += given == e["marker"]
    return {"runs": runs, **counts}


def with_truth(answers: list[dict], corrected: bool) -> list[dict]:
    """The answers with the human marks to score against: the original round, or with corrections applied."""
    if not corrected:
        return answers
    out = []
    for a in answers:
        c = a.get("corrected")
        out.append({**a, "human_total": c["total"], "human_points": c["points"]} if c else a)
    return out


def correction_summary(answers: list[dict], per_answer: dict[str, dict]) -> dict:
    """What a correction round changed, and whether each changed point moved towards a marker's mark."""
    out = {"answers": 0, "answers_changed": 0, "points": 0, "changed": 0, "raised": 0, "lowered": 0,
           "towards": 0, "away": 0, "same_distance": 0, "marks_before": 0.0, "marks_after": 0.0}
    for a in answers:
        c = a.get("corrected")
        if not c:
            continue
        out["answers"] += 1
        out["answers_changed"] += c["points"] != a["human_points"]
        out["marks_before"] += a["human_total"]
        out["marks_after"] += c["total"]
        marker = per_answer[a["answer_id"]]["final"]["points"] or {}
        for point_id, before in a["human_points"].items():
            after = c["points"][point_id]
            out["points"] += 1
            if after == before:
                continue
            out["changed"] += 1
            out["raised" if after > before else "lowered"] += 1
            if point_id in marker:
                d_before, d_after = abs(before - marker[point_id]), abs(after - marker[point_id])
                out["towards" if d_after < d_before else "away" if d_after > d_before else "same_distance"] += 1
    return out


# ── Formatting ───────────────────────────────────────────────────────────────

def cell(m: dict, metric: str) -> str:
    value, interval = m["values"][metric], m["intervals"][metric]
    if value is None:
        return "n/a"
    if metric in PERCENT:
        text = f"{value * 100:.0f}%"
        return text + (f" [{interval[0] * 100:.0f}, {interval[1] * 100:.0f}]" if interval else "")
    sign = "+" if metric == "bias" else ""
    text = f"{value:{sign}.2f}"
    return text + (f" [{interval[0]:{sign}.2f}, {interval[1]:{sign}.2f}]" if interval else "")


def metric_table(rows: list[tuple[str, dict]], first: str) -> list[str]:
    head = f"| {first} | n | " + " | ".join(METRIC_LABELS[m] for m in METRICS) + " | Run spread |"
    lines = [head, "|---|---|" + "---|" * (len(METRICS) + 1)]
    for label, m in rows:
        spread = "n/a" if m["spread"] is None else f"{m['spread']:.2f}"
        lines.append(f"| {label} | {m['n']} | " + " | ".join(cell(m, k) for k in METRICS) + f" | {spread} |")
    return lines


NOTES = """\
How to read these tables

- Every figure is on the test split only. Square brackets are 95% bootstrap intervals from resampling answers. \
With this few answers the intervals are wide, and a difference between two rows means little unless the \
interval on the difference excludes zero.
- MAE is the mean absolute difference from the human mark, in marks. Bias is the mean signed difference: \
positive means the marker gave more than the human.
- Within 1 is the share of answers within one mark of the human mark. Spearman is the rank correlation of the totals.
- Point precision is the share of points the marker awarded that the human also awarded. Point recall is the share \
of points the human awarded that the marker also awarded. Point agreement is the share of points given exactly \
the same mark. The holistic prompt gives only a total, so it has no point metrics.
- Run spread is the mean standard deviation of an answer's total across repeated runs. For a single-run setup it \
is over three independent runs; for the median of three it is over three independent medians.
- Answers are resampled individually, although answers to the same question are not independent, so the \
intervals are if anything too narrow.
"""


def setup_section(data: dict, analysis: list[tuple[dict, dict]], seed: int, resamples: int) -> list[str]:
    meta = data["meta"]
    lines = [
        f"## Setup comparison on {meta['model']}", "",
        f"{meta['test_answers']} test answers, effort {meta['effort']}, prompt `{meta['prompt_version']}`, "
        f"baseline prompt `{meta['holistic_version']}`. Ground truth: marker `{meta['ground_truth_marker']}`. "
        f"Old matcher: {meta.get('old_matcher', 'n/a')}.", "",
        "Each row from \"Rubric marking\" down adds one change to the row above it.", "",
    ]
    lines += metric_table([(e["label"], a["overall"]) for e, a in analysis], "Setup") + [""]

    lines += ["### Change in MAE from the row above", "",
              "Paired on the same answers. Negative is an improvement.", "",
              "| Setup | Compared with | Change in MAE | 95% interval |", "|---|---|---|---|"]
    by_key = {e["key"]: (e, a) for e, a in analysis}
    chain = [("holistic", "holistic_blind"), ("rubric", "holistic"), ("calibration", "rubric"),
             ("extras", "calibration"), ("median3", "extras"), ("median3", "holistic"), ("median3", "old_llm")]
    for key, previous in chain:
        if key in by_key and previous in by_key:
            diff = paired_mae_difference(by_key[previous][1]["records"], by_key[key][1]["records"], resamples, seed)
            if diff:
                lines.append(f"| {by_key[key][0]['label']} | {by_key[previous][0]['label']} | {diff[0]:+.2f} | [{diff[1][0]:+.2f}, {diff[1][1]:+.2f}] |")
    lines.append("")

    lines += ["### Calculation answers: change in MAE", "",
              "The same paired comparison on the calculation answers only. Negative is an improvement.", "",
              "| Setup | Compared with | Change in MAE | 95% interval |", "|---|---|---|---|"]
    for key, previous in (("rubric", "holistic"), ("median3", "holistic"), ("rubric", "old_llm"), ("median3", "old_llm")):
        if key in by_key and previous in by_key:
            calc = lambda records: [r for r in records if r.question_type == "calculation"]
            diff = paired_mae_difference(calc(by_key[previous][1]["records"]), calc(by_key[key][1]["records"]), resamples, seed)
            if diff:
                lines.append(f"| {by_key[key][0]['label']} | {by_key[previous][0]['label']} | {diff[0]:+.2f} | [{diff[1][0]:+.2f}, {diff[1][1]:+.2f}] |")
    lines.append("")

    for title, field, groups in (("By question type", "by_type", TYPES), ("By answer source", "by_source", SOURCES)):
        lines += [f"### {title}", ""]
        rows = [(f"{e['label']}: {g}", a[field][g]) for e, a in analysis for g in groups]
        lines += metric_table(rows, "Setup and group") + [""]

    lines += ["### Cost and failures", "",
              "| Setup | Model calls | Input tokens | Output tokens | Cost | Per answer | Per 100 marks of questions | Failed answers |",
              "|---|---|---|---|---|---|---|---|"]
    for e, a in analysis:
        lines.append(f"| {e['label']} | {a['calls']} | {a['input_tokens']:,} | {a['output_tokens']:,} | ${a['cost']:.4f} "
                     f"| ${a['cost_per_answer']:.5f} | ${a['cost_per_100_marks']:.4f} | {a['failed']} |")
    lines += ["", "Cost is for the runs that produce the scored mark (one run, or three for the median), at list prices. "
              "The embedding model in the old matcher runs locally and is not costed.", ""]

    lines += ["### Follow-through awards", "",
              "Counted over every single run of the calculation answers. A verified award was recomputed in code from the "
              "candidate's own figures. An unverified award could not be recomputed and rests on the model's judgement. "
              "A rejected claim is one the model made that the recomputation refused, so no marks were given.", "",
              "| Setup | Runs of calculation answers | Kind | Count | Human also gave the point marks | Human gave the same mark |",
              "|---|---|---|---|---|---|"]
    for e, _ in analysis:
        if e["kind"] != "rubric" or e.get("median"):
            continue
        ft = follow_through_counts(e, data["answers"])
        calc_runs = sum(len(r["single_runs"]) for aid, r in e["per_answer"].items()
                        if next(a for a in data["answers"] if a["answer_id"] == aid)["question_type"] == "calculation")
        for kind in ("verified", "unverified", "rejected"):
            c = ft[kind]
            share = f"{c['human_awarded']} of {c['n']}" if c["n"] else "none"
            same = f"{c['same_mark']} of {c['n']}" if c["n"] else "none"
            lines.append(f"| {e['label']} | {calc_runs} | {kind} | {c['n']} | {share} | {same} |")
    lines.append("")
    return lines


def model_section(data: dict, analysis: list[tuple[dict, dict]]) -> list[str]:
    lines = [f"## Model comparison: {data['setup_label'].lstrip('+ ')} setup, through the Batches API", "",
             f"The full `{data['setup']}` setup on each model, {data['meta']['test_answers']} test answers, batch prices.", ""]
    lines += metric_table([(e["model"], a["overall"]) for e, a in analysis], "Model") + [""]
    lines += ["Run spread here is the standard deviation of the three single runs behind each median, so it is "
              "comparable with the single-run rows above, not with the median row.", ""]
    lines += ["| Model | Model calls | Input tokens | Output tokens | Cost | Per answer | Per 100 marks of questions | Failed answers |",
              "|---|---|---|---|---|---|---|---|"]
    for e, a in analysis:
        lines.append(f"| {e['model']} | {a['calls']} | {a['input_tokens']:,} | {a['output_tokens']:,} | ${a['cost']:.4f} "
                     f"| ${a['cost_per_answer']:.5f} | ${a['cost_per_100_marks']:.4f} | {a['failed']} |")
    lines += ["", "Costs are from the token usage the Batches API reported for each request, at batch prices. "
              "A CP1 paper is 100 marks, so the last cost column is roughly the cost of marking one candidate's paper.", ""]
    seed, resamples = data["meta"]["bootstrap_seed"], data["meta"]["bootstrap_resamples"]
    lines += ["### Difference in MAE between models", "", "Paired on the same answers. Negative means the first model is closer to the human marks.", "",
              "| Model | Compared with | Difference in MAE | 95% interval | Cost ratio |", "|---|---|---|---|---|"]
    for i, (e2, a2) in enumerate(analysis):
        for e1, a1 in analysis[:i]:
            diff = paired_mae_difference(a1["records"], a2["records"], resamples, seed)
            if diff:
                lines.append(f"| {e2['model']} | {e1['model']} | {diff[0]:+.2f} | [{diff[1][0]:+.2f}, {diff[1][1]:+.2f}] | {a2['cost'] / a1['cost']:.0f}x |")
    lines.append("")
    for title, field, groups in (("By question type", "by_type", TYPES), ("By answer source", "by_source", SOURCES)):
        lines += [f"### {title}", ""]
        lines += metric_table([(f"{e['model']}: {g}", a[field][g]) for e, a in analysis for g in groups], "Model and group") + [""]
    return lines


# ── Charts ───────────────────────────────────────────────────────────────────

SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
SERIES = ("#2a78d6", "#eb6834", "#1baf7a")   # validated together for all-pairs use


def _axes(width: float, height: float):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, ax = plt.subplots(figsize=(width, height), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)
    return fig, ax


def _save(fig, name: str) -> Path:
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    path = CHART_DIR / name
    fig.savefig(path, facecolor=SURFACE, bbox_inches="tight")
    import matplotlib.pyplot as plt
    plt.close(fig)
    return path


def chart_setups(analysis: list[tuple[dict, dict]], model: str) -> Path:
    """MAE with its interval for each setup, in the order the changes were added."""
    fig, ax = _axes(8, 0.5 * len(analysis) + 1.4)
    labels = [e["label"] for e, _ in analysis]
    ys = list(range(len(analysis)))[::-1]
    for y, (e, a) in zip(ys, analysis):
        value, (low, high) = a["overall"]["values"]["mae"], a["overall"]["intervals"]["mae"]
        ax.plot([low, high], [y, y], color=SERIES[0], linewidth=2, solid_capstyle="round")
        ax.plot([value], [y], "o", color=SERIES[0], markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
        ax.text(high + 0.04, y, f"{value:.2f}", va="center", color=INK)
    ax.set_yticks(ys, labels, color=INK)
    ax.set_xlim(left=0)
    ax.xaxis.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.set_xlabel("Mean absolute error against the human mark, in marks (lower is better)", color=MUTED)
    ax.set_title(f"Accuracy as each change is added ({model}, test split, 95% intervals)", color=INK, loc="left")
    return _save(fig, "accuracy_by_setup.png")


def chart_types(analysis: list[tuple[dict, dict]], keys: list[str], model: str) -> Path:
    """MAE with its interval by question type, for a few setups side by side."""
    chosen = [(e, a) for e, a in analysis if e["key"] in keys][:3]
    fig, ax = _axes(8, 4.4)
    step = 0.24
    for i, (e, a) in enumerate(chosen):
        for j, t in enumerate(TYPES):
            m = a["by_type"][t]
            value, interval = m["values"]["mae"], m["intervals"]["mae"]
            if value is None:
                continue
            x = j + (i - (len(chosen) - 1) / 2) * step
            ax.plot([x, x], interval, color=SERIES[i], linewidth=2, solid_capstyle="round")
            ax.plot([x], [value], "o", color=SERIES[i], markersize=8, markeredgecolor=SURFACE, markeredgewidth=2,
                    label=e["label"].lstrip("+ ").capitalize() if j == 0 else None)
            ax.text(x + 0.035, value, f"{value:.2f}", va="center", color=INK, fontsize=9)
    counts = {t: chosen[0][1]["by_type"][t]["n"] for t in TYPES}
    ax.set_xticks(range(len(TYPES)), [f"{t}\n({counts[t]} answers)" for t in TYPES], color=INK)
    ax.set_xlim(-0.5, len(TYPES) - 0.4)
    ax.set_ylim(bottom=0)
    ax.yaxis.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.set_ylabel("Mean absolute error, marks (lower is better)", color=MUTED)
    ax.legend(frameon=False, labelcolor=INK, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, columnspacing=1.5, handletextpad=0.3)
    ax.set_title(f"Error by question type ({model}, test split, 95% intervals)", color=INK, loc="left", pad=30)
    return _save(fig, "error_by_type.png")


def chart_scatter(answers: list[dict], entry: dict, title: str, name: str) -> Path:
    """Marker's mark against the human mark, one dot per answer, coloured by question type."""
    import random

    fig, ax = _axes(5.6, 5.6)
    top = max(a["max_marks"] for a in answers)
    ax.plot([0, top], [0, top], color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.fill_between([0, top], [-1, top - 1], [1, top + 1], color=GRID, alpha=0.6, linewidth=0)
    rng = random.Random(0)
    for i, t in enumerate(TYPES):
        xs, ys = [], []
        for a in answers:
            total = entry["per_answer"][a["answer_id"]]["final"]["total"]
            if a["question_type"] == t and total is not None:
                xs.append(a["human_total"] + rng.uniform(-0.09, 0.09))
                ys.append(total + rng.uniform(-0.09, 0.09))
        ax.plot(xs, ys, "o", color=SERIES[i], markersize=8, markeredgecolor=SURFACE, markeredgewidth=1.5, label=t)
    ax.set_xlim(-0.4, top + 0.4)
    ax.set_ylim(-0.4, top + 0.4)
    ax.set_aspect("equal")
    ax.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.set_xlabel("Human mark", color=MUTED)
    ax.set_ylabel("Marker's mark", color=MUTED)
    ax.legend(frameon=False, labelcolor=INK, loc="upper left")
    ax.set_title(title, color=INK, loc="left")
    ax.text(top, 0, "Shaded band: within 1 mark.\nDots are nudged slightly so overlaps show.", ha="right", va="bottom", color=MUTED, fontsize=8)
    return _save(fig, name)


def chart_models(analysis: list[tuple[dict, dict]]) -> Path:
    """MAE with its interval against cost per 100 marks, one labelled dot per model."""
    fig, ax = _axes(7, 4.2)
    for e, a in analysis:
        value, (low, high) = a["overall"]["values"]["mae"], a["overall"]["intervals"]["mae"]
        x = a["cost_per_100_marks"]
        ax.plot([x, x], [low, high], color=SERIES[0], linewidth=2, solid_capstyle="round")
        ax.plot([x], [value], "o", color=SERIES[0], markersize=9, markeredgecolor=SURFACE, markeredgewidth=2)
        ax.annotate(f"{e['model']}\nMAE {value:.2f}, ${x:.3f}", (x, high), xytext=(0, 6), textcoords="offset points", ha="center", va="bottom", color=INK, fontsize=9)
    ax.set_xscale("log")
    ax.set_ylim(0, max(a["overall"]["intervals"]["mae"][1] for _, a in analysis) * 1.25)
    ax.margins(x=0.35)
    ax.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.set_xlabel("Cost per 100 marks of questions, US dollars, batch prices (log scale)", color=MUTED)
    ax.set_ylabel("Mean absolute error, marks", color=MUTED)
    ax.set_title("Accuracy and cost by model (test split, 95% intervals)", color=INK, loc="left")
    return _save(fig, "accuracy_and_cost_by_model.png")


# ── Entry point ──────────────────────────────────────────────────────────────

def _short(m: dict) -> str:
    return f"{cell(m, 'mae')} | {cell(m, 'bias')} | {cell(m, 'within_1')}"


def side_by_side(rows: list[tuple[str, dict, dict]]) -> list[str]:
    """Original and corrected marks next to each other, overall and for calculation answers."""
    lines = []
    for title, pick in (("All test answers", lambda a: a["overall"]), ("Calculation answers only", lambda a: a["by_type"]["calculation"])):
        lines += [f"### {title}", "",
                  "| Setup | n | MAE, original | MAE, corrected | Bias, original | Bias, corrected | Within 1, original | Within 1, corrected |",
                  "|---|---|---|---|---|---|---|---|"]
        for label, original, corrected in rows:
            o, c = pick(original), pick(corrected)
            lines.append(f"| {label} | {o['n']} | {cell(o, 'mae')} | {cell(c, 'mae')} | {cell(o, 'bias')} | {cell(c, 'bias')} "
                         f"| {cell(o, 'within_1')} | {cell(c, 'within_1')} |")
        lines.append("")
    return lines


def build_document(corrected: bool, charts_dir: Path) -> tuple[list[str], dict]:
    """The full results document against one version of the human marks. Also returns each entry's analysis."""
    global CHART_DIR
    CHART_DIR = charts_dir
    lines: list[str] = []
    charts: list[Path] = []
    analyses: dict = {}
    for path in sorted(EVAL_DIR.glob("setups_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        data["answers"] = with_truth(data["answers"], corrected)
        seed, resamples = data["meta"]["bootstrap_seed"], data["meta"]["bootstrap_resamples"]
        analysis = [(e, analyse(data["answers"], e, seed, resamples)) for e in data["setups"]]
        analyses.update({e["label"]: a for e, a in analysis})
        lines += setup_section(data, analysis, seed, resamples)
        model = data["meta"]["model"]
        charts.append(chart_setups(analysis, model))
        charts.append(chart_types(analysis, ["holistic", "rubric", "median3"], model))
        best = next(e for e, _ in analysis if e["key"] == "median3")
        charts.append(chart_scatter(data["answers"], best, f"Marker against human, full setup ({model})", "marker_vs_human.png"))
    models_path = EVAL_DIR / "models.json"
    if models_path.exists():
        data = json.loads(models_path.read_text(encoding="utf-8"))
        if data["models"]:
            data["answers"] = with_truth(data["answers"], corrected)
            seed, resamples = data["meta"]["bootstrap_seed"], data["meta"]["bootstrap_resamples"]
            analysis = [(e, analyse(data["answers"], e, seed, resamples)) for e in data["models"]]
            analyses.update({f"{e['model']} (batch, full setup)": a for e, a in analysis})
            lines += model_section(data, analysis)
            charts.append(chart_models(analysis))
            for e, _ in analysis:
                charts.append(chart_scatter(data["answers"], e, f"Marker against human ({e['model']}, batch)", f"marker_vs_human_{e['model']}.png"))
    prefix = charts_dir.relative_to(RESULTS_MD.parent)
    lines += ["## Charts", ""] + [f"![{c.stem.replace('_', ' ')}]({prefix}/{c.name})" for c in charts] + [""]
    return lines, analyses


def correction_section() -> list[str]:
    """What the correction round changed, measured against each marker."""
    lines = []
    sources = []
    for path in sorted(EVAL_DIR.glob("setups_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        sources += [(f"{e['label']} ({data['meta']['model']})", data["answers"], e["per_answer"]) for e in data["setups"] if e["key"] in ("rubric", "median3")]
    models_path = EVAL_DIR / "models.json"
    if models_path.exists():
        data = json.loads(models_path.read_text(encoding="utf-8"))
        sources += [(f"Full setup, batch ({e['model']})", data["answers"], e["per_answer"]) for e in data["models"]]
    if not sources or not any(a.get("corrected") for a in sources[0][1]):
        return lines
    first = correction_summary(sources[0][1], sources[0][2])
    lines += ["### What the correction round changed", "",
              f"{first['answers']} answers were re-marked, covering {first['points']} marking points. "
              f"{first['changed']} points changed on {first['answers_changed']} answers: {first['raised']} were raised and {first['lowered']} lowered. "
              f"The capped totals of these answers went from {first['marks_before']:g} to {first['marks_after']:g} marks in all.", "",
              "The re-marking was done without sight of the first round or of any marker output. For each changed point, "
              "the table says whether the new mark is closer to or further from what each marker gave.", "",
              "| Marker | Changed points | Moved towards the marker | Moved away | Same distance |", "|---|---|---|---|---|"]
    for label, answers, per_answer in sources:
        s = correction_summary(answers, per_answer)
        lines.append(f"| {label} | {s['changed']} | {s['towards']} | {s['away']} | {s['same_distance']} |")
    lines.append("")
    return lines


def build_all() -> int:
    if not sorted(EVAL_DIR.glob("setups_*.json")):
        print("error: no saved results in results/eval. Run `python -m eval.run_eval setups` first.")
        return 2
    has_corrections = any(a.get("corrected") for a in json.loads(sorted(EVAL_DIR.glob("setups_*.json"))[0].read_text(encoding="utf-8"))["answers"])
    original_md = RESULTS_MD.with_name("eval_results_original_marks.md")
    original_lines, original = build_document(False, REPO_ROOT / "results" / "charts" / ("original_marks" if has_corrections else ""))
    if not has_corrections:
        RESULTS_MD.write_text("\n".join(["# Evaluation results", "", NOTES] + original_lines).rstrip() + "\n", encoding="utf-8")
        print(f"Wrote {RESULTS_MD.relative_to(REPO_ROOT)}")
        return 0
    corrected_lines, corrected = build_document(True, REPO_ROOT / "results" / "charts")
    head = ["# Evaluation results", "",
            "The human marks used here include the correction round: the calculation test answers were re-marked "
            "with follow-through applied consistently. The same tables against the first-round marks are in "
            f"`{original_md.name}`. Both sets of marks are kept in `data/public/marks/`.", "", NOTES,
            "## Original and corrected marks side by side", ""]
    head += side_by_side([(label, original[label], corrected[label]) for label in original]) + correction_section()
    RESULTS_MD.write_text("\n".join(head + corrected_lines).rstrip() + "\n", encoding="utf-8")
    original_md.write_text("\n".join(["# Evaluation results against the first-round human marks", "",
                                      "Kept for comparison. The headline results are in `eval_results.md`.", "", NOTES] + original_lines).rstrip() + "\n", encoding="utf-8")
    print(f"Wrote {RESULTS_MD.relative_to(REPO_ROOT)} and {original_md.relative_to(REPO_ROOT)}, with charts in results/charts/")
    return 0
