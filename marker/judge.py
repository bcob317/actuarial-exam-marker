"""Judges: one call takes a question and an answer and returns a verdict per marking point.

AnthropicJudge calls the Claude API with a schema-constrained response.
StubJudge is an offline word-overlap heuristic. It exists so the tests and a
fresh-clone smoke run need no API key. It is not a marker and its marks mean nothing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

from .prompts import CalibrationExample, build_user_content, system_prompt
from .schema import Question

Verdict = Literal["awarded", "partial", "not_awarded"]


class PointJudgement(BaseModel):
    point_id: str
    verdict: Verdict
    marks: float
    evidence: list[str]
    reason: str


class Judgement(BaseModel):
    points: list[PointJudgement]


Basis = Literal["exact", "follow_through"]


class CalcPointJudgement(PointJudgement):
    """A calculation point also says how it was awarded and what figure the candidate reached."""

    basis: Basis
    candidate_value: float | None


class CalcJudgement(BaseModel):
    points: list[CalcPointJudgement]


class ExtraPoint(BaseModel):
    description: str
    evidence: list[str]
    reason: str


class JudgementWithExtras(Judgement):
    extra_points: list[ExtraPoint]


class CalcJudgementWithExtras(CalcJudgement):
    extra_points: list[ExtraPoint]


def output_model(calculation: bool, extra_points: bool) -> type[BaseModel]:
    """The response schema for a question: calculation questions add follow-through fields."""
    if calculation:
        return CalcJudgementWithExtras if extra_points else CalcJudgement
    return JudgementWithExtras if extra_points else Judgement


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_creation_input_tokens + other.cache_creation_input_tokens,
            self.cache_read_input_tokens + other.cache_read_input_tokens,
        )

    def to_dict(self) -> dict:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_creation_input_tokens": self.cache_creation_input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
        }


@dataclass(frozen=True)
class JudgeResponse:
    judgement: Judgement
    usage: Usage
    model: str


class JudgeError(RuntimeError):
    """The judge could not produce a judgement. Never treated as a mark of zero."""


class Judge(Protocol):
    name: str

    def judge(
        self,
        question: Question,
        answer_text: str,
        examples: list[CalibrationExample] | None = None,
        extra_points: bool = False,
    ) -> JudgeResponse: ...


# ── Claude ───────────────────────────────────────────────────────────────────

class AnthropicJudge:
    def __init__(self, model: str, effort: str, max_tokens: int, client=None) -> None:
        self.name = model
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens
        self._client = client

    def _get_client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def judge(
        self,
        question: Question,
        answer_text: str,
        examples: list[CalibrationExample] | None = None,
        extra_points: bool = False,
    ) -> JudgeResponse:
        import anthropic

        calculation = question.question_type == "calculation"
        try:
            response = self._get_client().messages.parse(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system_prompt(extra_points, calculation),
                messages=[{"role": "user", "content": build_user_content(question, answer_text, examples)}],
                output_config={"effort": self._effort},
                output_format=output_model(calculation, extra_points),
            )
        except anthropic.AuthenticationError as exc:
            raise JudgeError(
                "The API rejected the credentials. Put a valid ANTHROPIC_API_KEY in .env, "
                "or run with --judge stub to try the pipeline offline."
            ) from exc
        except TypeError as exc:
            # The SDK raises TypeError when it cannot resolve any credentials.
            raise JudgeError(
                "No API credentials found. Put ANTHROPIC_API_KEY in .env, "
                "or run with --judge stub to try the pipeline offline."
            ) from exc

        usage = _usage_from(response.usage)
        if response.stop_reason == "refusal":
            raise JudgeError("The model declined to mark this answer (stop_reason: refusal).")
        if response.stop_reason == "max_tokens":
            raise JudgeError("The response was cut off at max_tokens; raise judge.max_tokens.")
        if response.parsed_output is None:
            raise JudgeError("The response did not contain a judgement matching the schema.")
        return JudgeResponse(judgement=response.parsed_output, usage=usage, model=response.model)


def request_params(
    model: str,
    effort: str,
    max_tokens: int,
    question: Question,
    answer_text: str,
    examples: list[CalibrationExample] | None = None,
    extra_points: bool = False,
) -> dict:
    """The request `AnthropicJudge.judge` sends, as plain parameters for `messages.create`.

    The evaluation harness uses this to cache responses and to submit the same
    requests through the Batches API. The schema is built the same way the SDK's
    `messages.parse` builds it, so both routes send an identical request.
    """
    import anthropic
    from pydantic import TypeAdapter

    calculation = question.question_type == "calculation"
    schema = anthropic.transform_schema(TypeAdapter(output_model(calculation, extra_points)).json_schema())
    return {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt(extra_points, calculation),
        "messages": [{"role": "user", "content": build_user_content(question, answer_text, examples)}],
        "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    }


def judgement_from_text(text: str, question: Question, extra_points: bool = False) -> Judgement:
    """Parse the JSON text of a response to `request_params` into a judgement."""
    from pydantic import ValidationError

    try:
        return output_model(question.question_type == "calculation", extra_points).model_validate_json(text)
    except ValidationError as exc:
        raise JudgeError("The response did not contain a judgement matching the schema.") from exc


def _usage_from(usage) -> Usage:
    return Usage(
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )


# ── Offline stub ─────────────────────────────────────────────────────────────

_STOPWORDS = frozenset(
    "a an and are as at be by for from in is it its of on or that the this to with may can "
    "might which such than more less be been will would could should any each not no".split()
)
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_SEGMENT_SPLIT = re.compile(r"\n+|(?<=[.;!?])\s+")


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOPWORDS and len(w) > 1}


class StubJudge:
    """Awards a point when one sentence of the answer shares enough words with it."""

    name = "stub"

    def __init__(self, threshold: float = 0.5) -> None:
        self._threshold = threshold

    def judge(
        self,
        question: Question,
        answer_text: str,
        examples: list[CalibrationExample] | None = None,
        extra_points: bool = False,
    ) -> JudgeResponse:
        segments = [s.strip(" \t-*•") for s in _SEGMENT_SPLIT.split(answer_text)]
        segments = [s for s in segments if s]
        points = []
        for p in question.marking_points:
            best_score, best_segment = 0.0, ""
            for candidate in [p.description, *p.alternatives]:
                target = _tokens(candidate)
                if not target:
                    continue
                for seg in segments:
                    score = len(target & _tokens(seg)) / len(target)
                    if score > best_score:
                        best_score, best_segment = score, seg
            awarded = best_score >= self._threshold
            points.append(
                PointJudgement(
                    point_id=p.id,
                    verdict="awarded" if awarded else "not_awarded",
                    marks=p.marks if awarded else 0.0,
                    evidence=[best_segment] if awarded else [],
                    reason=f"stub: word overlap {best_score:.2f}",
                )
            )
        judgement = JudgementWithExtras(points=points, extra_points=[]) if extra_points else Judgement(points=points)
        return JudgeResponse(judgement=judgement, usage=Usage(), model="stub")


def make_judge(kind: str, model: str, effort: str, max_tokens: int) -> Judge:
    if kind == "stub":
        return StubJudge()
    return AnthropicJudge(model=model, effort=effort, max_tokens=max_tokens)
