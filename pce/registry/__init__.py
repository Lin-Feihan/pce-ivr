"""Financial definition registry. Category modules own the methods and their domains."""

import keyword
import re
from dataclasses import replace
from types import MappingProxyType

from . import returns, statements, synergies, transactions, valuation
from .core import require

_specs = [
    *statements.SPECS,
    *valuation.SPECS,
    *transactions.SPECS,
    *synergies.SPECS,
    *returns.SPECS,
]
_categories = dict(zip("ABCDEFGHI", (10, 18, 30, 40, 54, 67, 76, 87, 98)))
_legacy = {"net_margin", "growth", "to_ev", "to_equity", "ev_ebitda", "premium"}


def _register(specs):
    catalog = {}
    numbers = set()
    for spec in specs:
        if spec.id in catalog or spec.number in numbers:
            raise ValueError("Duplicate financial definition")
        numbers.add(spec.number)
        category = spec.category or next(
            (k for k, end in _categories.items() if spec.number <= end), None
        )
        if not category:
            raise ValueError(f"Missing category for {spec.id}")
        catalog[spec.id] = replace(
            spec, category=category, allow_unobserved_repair=spec.id in _legacy
        )
    return MappingProxyType(catalog)


REGISTRY = _register(_specs)


def definition(c):
    require(c and c.formula in REGISTRY, "DEFINITION_REQUIRED")
    spec = REGISTRY[c.formula]
    require(c.variant in (None, spec.variant), "UNSUPPORTED_METHODOLOGY")
    require(not spec.complete or c.adjustments_complete, "COMPLETE_SCHEDULE_REQUIRED")
    require(not (c.adjustments or c.schedules) or spec.expand, "UNSUPPORTED_SCHEDULE")
    require(not c.schedules or all(c.schedules.values()), "EMPTY_SCHEDULE")
    require(not (c.adjustments and c.schedules), "MIXED_SCHEDULES")
    scheduled = [key for group in c.schedules.values() for key in group]
    keys = scheduled + list(c.adjustments or {})
    require(len(keys) <= 128, "SCHEDULE_TOO_LARGE")
    require(len(keys) == len(set(keys)), "DUPLICATE_COMPONENT", True)
    require(
        all(
            re.fullmatch("[a-z][a-z0-9_]{0,63}", k) and not keyword.iskeyword(k)
            for k in keys
        ),
        "INVALID_COMPONENT_NAME",
    )
    required = spec.roles(c)
    require(set(keys) == required.keys() - spec.inputs.keys(), "UNUSED_SCHEDULE")
    return spec, required
