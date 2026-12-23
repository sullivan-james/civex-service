"""Restricted boolean expression evaluator for `StepDef.if_` (CIVEX-129).

A step's `if:` is parsed with `ast.parse` but never `eval()`/`compile()`'d --
only a small whitelist of node types is walked: `and`/`or`/`not`, comparisons
(`==`, `!=`, `<`, `<=`, `>`, `>=`), literals, and the names of Value ports
given above the step. Anything else
(calls, subscripts, arithmetic, comprehensions, ...) is rejected before it's
ever evaluated.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from typing import Any

_ALLOWED_COMPARE_OPS: dict[type[ast.cmpop], Any] = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
}


class ConditionError(ValueError):
    """An `if:` expression is malformed, unsafe, or references something
    that can't be resolved."""


class Skipped:
    """What an `if:` reads for a Value a skipped step would have given: falsy,
    and equal to nothing, so a step that hangs on it is skipped too."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "<skipped>"


SKIPPED = Skipped()


def parse_condition(expr: str) -> ast.expr:
    """Parse `expr` and validate it uses only the safe subset. Returns the
    AST body (not yet evaluated) for reuse by both static reference
    checking (contract_validation) and run-time evaluation (executor)."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise ConditionError(f"Invalid 'if' expression {expr!r}: {e}") from e
    _validate_node(tree.body, expr)
    return tree.body


def _validate_node(node: ast.expr, expr: str) -> None:
    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            raise ConditionError(f"Unsupported operator in 'if' expression {expr!r}")
        for value in node.values:
            _validate_node(value, expr)
        return

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, ast.Not):
            raise ConditionError(f"Unsupported operator in 'if' expression {expr!r}")
        _validate_node(node.operand, expr)
        return

    if isinstance(node, ast.Compare):
        _validate_node(node.left, expr)
        for op, comparator in zip(node.ops, node.comparators):
            if type(op) not in _ALLOWED_COMPARE_OPS:
                raise ConditionError(
                    f"Unsupported comparison operator in 'if' expression {expr!r}"
                )
            _validate_node(comparator, expr)
        return

    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return

    if isinstance(node, ast.Constant):
        return

    raise ConditionError(f"Unsupported expression in 'if' {expr!r}: {ast.dump(node)}")


def condition_names(expr: str) -> list[str]:
    """Every port an `if:` expression reads, for checking against the ports
    given above the step (`contract_validation`)."""
    body = parse_condition(expr)
    return [node.id for node in ast.walk(body) if isinstance(node, ast.Name)]


def evaluate_condition(expr: str, values: Mapping[str, Any]) -> bool:
    """Evaluate an already-save-time-validated `if:` expression against the
    Value ports given so far in a run (`values`, by port name)."""
    body = parse_condition(expr)
    try:
        return bool(_eval(body, expr, values))
    except ConditionError:
        raise
    except Exception as e:
        raise ConditionError(f"Error evaluating 'if' expression {expr!r}: {e}") from e


def _eval(node: ast.expr, expr: str, values: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.BoolOp):
        parts = (_eval(v, expr, values) for v in node.values)
        return all(parts) if isinstance(node.op, ast.And) else any(parts)

    if isinstance(node, ast.UnaryOp):
        return not _eval(node.operand, expr, values)

    if isinstance(node, ast.Compare):
        left = _eval(node.left, expr, values)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval(comparator, expr, values)
            if not _ALLOWED_COMPARE_OPS[type(op)](left, right):
                return False
            left = right
        return True

    if isinstance(node, ast.Name):
        if node.id not in values:
            raise ConditionError(
                f"'if' expression {expr!r} reads '{node.id}', which no step "
                "above has given"
            )
        return values[node.id]

    if isinstance(node, ast.Constant):
        return node.value

    raise ConditionError(f"Unsupported expression in 'if' {expr!r}")
