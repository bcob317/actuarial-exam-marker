"""Numbers for calculation marking: scheme formulas, figures in an answer, and tolerances.

A calculation point can carry a `formula` giving its value in terms of earlier
points, for example "1000 * p2". Formulas are plain arithmetic and are evaluated
by walking the syntax tree; nothing is ever passed to eval().
"""
from __future__ import annotations

import ast
import operator
import re

DEFAULT_RELATIVE_TOLERANCE = 0.001          # exact match, when a point gives no tolerance
FOLLOW_THROUGH_RELATIVE_TOLERANCE = 0.005   # room for the candidate rounding their own figures

_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}


class FormulaError(ValueError):
    pass


def _parse(formula: str) -> ast.expr:
    try:
        tree = ast.parse(formula.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"formula {formula!r} is not valid arithmetic") from exc
    for node in ast.walk(tree):
        allowed = (
            isinstance(node, (ast.Expression, ast.Name, ast.Load))
            or (isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool))
            or (isinstance(node, ast.BinOp) and type(node.op) in _BINARY)
            or (isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY)
            or isinstance(node, tuple(_BINARY) + tuple(_UNARY))
        )
        if not allowed:
            raise FormulaError(f"formula {formula!r} may only use numbers, point ids and + - * / ** ( )")
    return tree.body


def formula_names(formula: str) -> list[str]:
    """The point ids a formula refers to, in order of first appearance."""
    names: list[str] = []
    for node in ast.walk(_parse(formula)):
        if isinstance(node, ast.Name) and node.id not in names:
            names.append(node.id)
    return names


def evaluate(formula: str, values: dict[str, float]) -> float:
    """Evaluate a formula with a figure for each point id it refers to."""

    def walk(node: ast.expr) -> float:
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise FormulaError(f"no figure for {node.id!r}")
            return float(values[node.id])
        if isinstance(node, ast.BinOp):
            return _BINARY[type(node.op)](walk(node.left), walk(node.right))
        return _UNARY[type(node.op)](walk(node.operand))  # UnaryOp

    try:
        return walk(_parse(formula))
    except (ZeroDivisionError, OverflowError) as exc:
        raise FormulaError(f"formula {formula!r} cannot be evaluated: {exc}") from exc


_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?|(?<![\w.])\.\d+")


def numbers_in(text: str) -> list[float]:
    """Every number written in a piece of text, with thousands separators removed."""
    out = []
    for token in _NUMBER.findall(text):
        try:
            out.append(float(token.replace(",", "")))
        except ValueError:
            continue
    return out


def figure_in_answer(value: float, answer_text: str) -> bool:
    """True when the answer contains this figure exactly as a written number."""
    return any(abs(n - value) <= 1e-9 * max(1.0, abs(value)) for n in numbers_in(answer_text))


def within(value: float, target: float, tolerance: float) -> bool:
    return abs(value - target) <= tolerance + 1e-12


def exact_tolerance(scheme_value: float, tolerance: float | None) -> float:
    return tolerance if tolerance is not None else DEFAULT_RELATIVE_TOLERANCE * abs(scheme_value)


def follow_through_tolerance(expected: float, tolerance: float | None) -> float:
    return max(tolerance or 0.0, FOLLOW_THROUGH_RELATIVE_TOLERANCE * abs(expected))
