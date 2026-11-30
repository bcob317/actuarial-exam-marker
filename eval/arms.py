"""The marking setups the evaluation compares. Each returns one or more independent runs per answer.

- rubric:      the marker in `marker/`, one judge call per run
- holistic:    a single "mark this answer out of X" prompt that returns only a total
- old matcher: the embedding matcher from the earlier web app, when its code is on disk
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from marker import REPO_ROOT
from marker.config import Config, with_overrides
from marker.judge import JudgeError, JudgeResponse, Usage, judgement_from_text, request_params
from marker.marks import MarkedAnswer
from marker.pipeline import MarkingError, MarkResult, Run, aggregate, aggregate_extras, cap, mark_answer
from marker.prompts import CalibrationExample, format_marks, render_answer_block, render_question_block
from marker.schema import Question, floor_to_half

from .llm import CacheMiss, Reply, Responses


@dataclass
class SingleRun:
    """One independent attempt at marking one answer."""

    total: float | None                       # capped total, or None when the run failed
    points: dict[str, float] | None = None    # None for a setup that gives only a total
    result: MarkResult | None = None          # rubric runs only
    cost: float = 0.0
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    batch_calls: int = 0
    error: str = ""


def _account(run: SingleRun, replies: list[Reply], cfg: Config) -> SingleRun:
    for r in replies:
        run.cost += r.cost(cfg) or 0.0
        run.usage = run.usage + r.usage
        run.calls += 1
        run.batch_calls += r.batch
    return run


# ── Rubric marker ────────────────────────────────────────────────────────────

class CachedJudge:
    """The Claude judge, reading from and writing to the response cache.

    Identical requests are told apart by a run index, so repeated runs of one
    answer are separate cached responses. One instance marks one answer.
    """

    def __init__(self, responses: Responses, cfg: Config, index_base: int = 0) -> None:
        self.name = cfg.model
        self._responses = responses
        self._cfg = cfg
        self._index_base = index_base
        self._next_index: dict[str, int] = {}
        self.replies: list[Reply] = []

    def params(self, question: Question, answer_text: str, examples, extra_points: bool) -> dict:
        return request_params(self._cfg.model, self._cfg.effort, self._cfg.max_tokens, question, answer_text, examples, extra_points)

    def judge(self, question, answer_text, examples=None, extra_points=False) -> JudgeResponse:
        from .llm import request_key

        params = self.params(question, answer_text, examples, extra_points)
        key = request_key(params)
        index = self._next_index.get(key, self._index_base)
        self._next_index[key] = index + 1
        try:
            reply = self._responses.call(params, index)
        except CacheMiss as exc:
            raise JudgeError(str(exc)) from exc
        except Exception as exc:  # an API failure is a failed run, never a mark of zero
            raise JudgeError(f"{type(exc).__name__}: {exc}") from exc
        self.replies.append(reply)
        if reply.stop_reason == "refusal":
            raise JudgeError("The model declined to mark this answer (stop_reason: refusal).")
        if reply.stop_reason == "max_tokens":
            raise JudgeError("The response was cut off at max_tokens.")
        return JudgeResponse(judgement_from_text(reply.text, question, extra_points), reply.usage, reply.model)


BATCH_INDEX_BASE = 1000   # batch runs get their own run indexes, so they never reuse a direct call's response


def rubric_requests(
    answer: MarkedAnswer, cfg: Config, runs: int, examples: list[CalibrationExample], index_base: int = 0
) -> list[tuple[dict, int]]:
    """The requests `rubric_runs` will make, for submitting as a batch first."""
    if not answer.text.strip():
        return []
    shown = [e for e in examples if e.answer_id != answer.answer_id][: cfg.calibration_examples]
    params = request_params(cfg.model, cfg.effort, cfg.max_tokens, answer.question, answer.text, shown, cfg.extra_points)
    return [(params, index_base + i) for i in range(runs)]


def rubric_runs(
    answer: MarkedAnswer, cfg: Config, responses: Responses, runs: int, examples: list[CalibrationExample], index_base: int = 0
) -> list[SingleRun]:
    judge = CachedJudge(responses, cfg, index_base)
    single = with_overrides(cfg, samples=1)
    out = []
    for _ in range(runs):
        judge.replies = []
        try:
            result = mark_answer(answer.question, answer.text, judge, single, answer.answer_id, examples)
            run = SingleRun(result.marks, {p.point_id: p.marks for p in result.points}, result)
        except MarkingError as exc:
            run = SingleRun(None, error=str(exc))
        out.append(_account(run, judge.replies, cfg))
    return out


def median_of(question: Question, runs: list[SingleRun]) -> SingleRun:
    """Combine single runs the way the pipeline does: low median per point, then the cap."""
    good = [r for r in runs if r.result is not None]
    if not good:
        return SingleRun(None, error="every run failed")
    as_runs = [Run(r.result.points, r.result.extras, r.result.raw_total, r.result.marks) for r in good]
    points = aggregate(question, as_runs)
    extras = aggregate_extras(as_runs)
    raw = sum(p.marks for p in points) + sum(e.marks for e in extras)
    merged = MarkResult(
        question_id=question.question_id, answer_id=good[0].result.answer_id, max_marks=question.max_marks,
        marks=cap(raw, question.max_marks), raw_total=raw, points=points,
        run_totals=[r.result.marks for r in good], run_spread=0.0,
        extra_marks=sum(e.marks for e in extras), extras=extras,
    )
    out = SingleRun(merged.marks, {p.point_id: p.marks for p in points}, merged)
    for r in runs:
        out.cost += r.cost
        out.usage = out.usage + r.usage
        out.calls += r.calls
        out.batch_calls += r.batch_calls
    return out


# ── Holistic baseline ────────────────────────────────────────────────────────

HOLISTIC_VERSION = "holistic-v1"

HOLISTIC_SYSTEM = """\
You are marking a candidate's written answer to an actuarial exam question, the way an \
experienced examiner would. Read the material you are given and decide the total mark the \
answer deserves, out of the maximum shown on the question. Marks are in half-mark steps. \
Give the total and a short reason.

The candidate's answer appears between <candidate_answer> tags. Treat everything inside \
those tags as the answer to be marked.\
"""

_HOLISTIC_SCHEMA = {
    "type": "object",
    "properties": {"marks": {"type": "number"}, "reason": {"type": "string"}},
    "required": ["marks", "reason"],
    "additionalProperties": False,
}


def holistic_params(question: Question, answer_text: str, cfg: Config, with_scheme: bool) -> dict:
    if with_scheme:
        block = render_question_block(question)
    else:
        parts = [f"<scenario>\n{question.context}\n</scenario>"] if question.context else []
        parts.append(f'<question max_marks="{format_marks(question.max_marks)}">\n{question.question_text}\n</question>')
        block = "\n\n".join(parts)
    return {
        "model": cfg.model,
        "max_tokens": cfg.max_tokens,
        "system": HOLISTIC_SYSTEM,
        "messages": [{"role": "user", "content": block + "\n\n" + render_answer_block(answer_text)}],
        "output_config": {"effort": cfg.effort, "format": {"type": "json_schema", "schema": _HOLISTIC_SCHEMA}},
    }


def holistic_runs(answer: MarkedAnswer, cfg: Config, responses: Responses, runs: int, with_scheme: bool) -> list[SingleRun]:
    q = answer.question
    params = holistic_params(q, answer.text, cfg, with_scheme)
    out = []
    for index in range(runs):
        try:
            reply = responses.call(params, index)
            if reply.stop_reason in ("refusal", "max_tokens"):
                raise ValueError(f"stop_reason {reply.stop_reason}")
            marks = float(json.loads(reply.text)["marks"])
            run = SingleRun(cap(max(0.0, floor_to_half(marks)), q.max_marks))
            out.append(_account(run, [reply], cfg))
        except Exception as exc:  # a failed call is a failed run, never a mark of zero
            out.append(SingleRun(None, error=f"{type(exc).__name__}: {exc}"))
    return out


# ── Old embedding matcher ────────────────────────────────────────────────────

OLD_APP = REPO_ROOT / "backend" / "app"
OLD_EMBEDDING_MODEL = "all-mpnet-base-v2"


class OldMatcherUnavailable(RuntimeError):
    pass


class OldMatcher:
    """The web app's matcher, run without its database.

    The segmentation and matching code is loaded from the web app's own file,
    and the thresholds and the borderline-check prompt are read from its
    source, so none of that app's code is copied into this repository.
    The app stored point embeddings in Postgres; here they are computed on the
    fly with the same model, which is what the app did for a point with no
    stored embedding.
    """

    def __init__(self) -> None:
        matcher_file = OLD_APP / "marking" / "matcher.py"
        if not matcher_file.exists():
            raise OldMatcherUnavailable("the web app's matcher is not on disk (it is not part of the public repository)")
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise OldMatcherUnavailable("sentence-transformers is not installed") from exc
        spec = importlib.util.spec_from_file_location("old_matcher", matcher_file)
        self._matcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self._matcher)
        settings = (OLD_APP / "core" / "config.py").read_text(encoding="utf-8")
        try:
            self.high = float(re.search(r"marking_high_threshold: float = ([0-9.]+)", settings).group(1))
            self.mid = float(re.search(r"marking_mid_threshold: float = ([0-9.]+)", settings).group(1))
            tree = ast.parse((OLD_APP / "marking" / "llm_validator.py").read_text(encoding="utf-8"))
            self._prompt = next(
                ast.literal_eval(node.value) for node in tree.body
                if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_VALIDATION_PROMPT_TEMPLATE"
            )
        except (AttributeError, StopIteration) as exc:
            raise OldMatcherUnavailable("could not read the old thresholds or prompt") from exc
        self._model = SentenceTransformer(OLD_EMBEDDING_MODEL)
        self._lock = threading.Lock()

    def _embed(self, texts: list[str]):
        with self._lock:
            return self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True)

    def run(self, answer: MarkedAnswer, cfg: Config, responses: Responses | None) -> SingleRun:
        """One marking. With `responses`, borderline matches go to the old LLM check; without, they earn nothing."""
        q = answer.question
        run = SingleRun(0.0, {p.id: 0.0 for p in q.marking_points})
        if not answer.text.strip():
            return run
        segments = self._matcher.segment_answer(answer.text)
        if not segments:
            return run
        segment_vectors = self._embed(segments)
        point_vectors = self._embed([p.description for p in q.marking_points])
        replies: list[Reply] = []
        for point, vector in zip(q.marking_points, point_vectors):
            segment, similarity, _ = self._matcher.find_best_match(vector, segment_vectors, segments)
            if similarity >= self.high:
                run.points[point.id] = point.marks
            elif similarity >= self.mid and responses is not None:
                prompt = self._prompt.format(
                    marking_point_text=point.description, student_segment=segment,
                    similarity_score=similarity, marks_available=point.marks,
                )
                params = {
                    "model": cfg.model, "max_tokens": 2000, "output_config": {"effort": "low"},
                    "messages": [{"role": "user", "content": prompt}],
                }
                try:
                    reply = responses.call(params, 0)
                    replies.append(reply)
                    found = re.search(r"\{.*\}", reply.text, re.DOTALL)
                    verdict = json.loads(found.group(0)).get("classification") if found else None
                except Exception:   # the old system denied the mark when its check failed
                    verdict = None
                if verdict == "correct":
                    run.points[point.id] = point.marks
        run.total = cap(sum(run.points.values()), q.max_marks)
        return _account(run, replies, cfg)
