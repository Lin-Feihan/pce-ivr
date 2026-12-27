"""A small rational expression language shared by reference math and C5."""

import ast
import operator
from fractions import Fraction

from .core import Issue, require

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def parse(source, names, *, submitted=False):
    require(len(source) <= (512 if submitted else 16384), "OUTSIDE_SUBSET")
    require(source.isascii() and "#" not in source, "OUTSIDE_SUBSET")
    try:
        tree = ast.parse(source.strip(), mode="eval").body
    except (ValueError, SyntaxError, RecursionError):
        raise Issue("OUTSIDE_SUBSET") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            require(node.id in names, "UNKNOWN_VARIABLE")
        elif isinstance(node, ast.Constant):
            require(
                type(node.value) is int and 0 <= node.value <= 10000, "OUTSIDE_SUBSET"
            )
        else:
            require(isinstance(node, (ast.BinOp, ast.Load, *OPS)), "OUTSIDE_SUBSET")
    return tree


def compute(node, values):
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.Constant):
        return Fraction(node.value)
    return OPS[type(node.op)](compute(node.left, values), compute(node.right, values))


def calculate(spec, c, values, *, arithmetic_only=False):
    if not arithmetic_only or spec.compute:
        for name in spec.positive:
            require(values[name] > 0, "POSITIVE_BASE_REQUIRED")
        for name in spec.nonnegative:
            require(values[name] >= 0, "NEGATIVE_MAGNITUDE", True)
        for name in spec.fractions:
            require(0 <= values[name] <= 1, "FRACTION_OUT_OF_RANGE", True)
        if spec.domain:
            spec.domain(values)
    try:
        if spec.compute:
            return spec.compute(values)
        return compute(parse(spec.canonical(c), values), values)
    except ZeroDivisionError:
        raise Issue("ZERO_DENOMINATOR") from None
