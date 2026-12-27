"""Structured checks under researcher-supplied analysis and scenario policies."""

from decimal import Decimal
from fractions import Fraction
from typing import Literal

from pydantic import Field

from .calc import calculation
from .facts import number, result
from .models import Model
from .semantic import Span, documents


class Basis(Model):
    tax: Literal["pre", "post"] | None = None
    prices: Literal["nominal", "real"] | None = None
    ownership: Literal["firm", "equity"] | None = None
    currency: str | None = None
    measure: str | None = None


class Method(Model):
    analysis: str | None = None
    objective: str
    allowed: list[str]
    compare: list[Literal["tax", "prices", "ownership", "currency", "measure"]]
    left: Basis
    right: Basis
    components: list[str] = Field(default_factory=list)
    require_unique: bool = False


class Constraint(Model):
    kind: Literal["forecast", "assumption"]
    unit: str
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    allowed_sources: list[str]
    reviewed_basis: list[Span] = Field(default_factory=list)


class Assumption(Model):
    disclosed: bool | None = None
    kind: Literal["forecast", "assumption", "fact"] | None = None
    value: Decimal | None = None
    unit: str | None = None
    basis: Span | None = None


class Scenario(Model):
    required: dict[str, Constraint]
    observed: dict[str, Assumption]
    ordered: list[tuple[str, str]] = Field(default_factory=list)


def logic(ctx, rule, key, policy):
    c = ctx.claim.calculation
    if not c and not (policy and policy.analysis):
        return result(rule, key, "NO_CALCULATION", status="N/A")
    if (
        not policy
        or not policy.objective.strip()
        or not policy.allowed
        or not policy.compare
    ):
        return result(rule, key, "METHOD_POLICY_REQUIRED")
    if (c.formula if c else policy.analysis) not in policy.allowed:
        return result(rule, key, "INAPPLICABLE_METHOD", policy.objective, fail=True)
    missing = False
    for attr in policy.compare:
        a, b = getattr(policy.left, attr), getattr(policy.right, attr)
        if not a or not b:
            missing = True
        elif a != b:
            return result(rule, key, "BASIS_MISMATCH", f"{attr}: {a} vs {b}", fail=True)
    if policy.require_unique:
        missing |= not policy.components
        if len(set(policy.components)) != len(policy.components):
            return result(rule, key, "DOUBLE_COUNT", fail=True)
    if c and not missing:
        return calculation(ctx, rule, key, [])
    return result(rule, key, "BASIS_REQUIRED" if missing else "OK")


def assumptions(ctx, rule, key, scenario, *, semantic=False, derived_ids=()):
    if scenario is None:
        return result(rule, key, "SCENARIO_REQUIRED")
    c = ctx.claim.calculation
    for role, fid in c.inputs.items() if c else ():
        if fid in derived_ids or fid not in ctx.claim.facts:
            continue
        fact = ctx.claim.facts[fid]
        if fact.kind == "historical":
            if role in scenario.required:
                return result(
                    rule, key, "HISTORICAL_INPUT_AS_ASSUMPTION", role, fail=True
                )
            continue
        a = scenario.observed.get(role)
        b = ctx.claim.bindings.get(fid)
        if (
            role not in scenario.required
            or not b
            or not a
            or not a.basis
            or not a.kind
            or not a.unit
            or a.value is None
            or number(fact.value) is None
        ):
            return result(rule, key, "INPUT_SCENARIO_REQUIRED", role)
        if (
            a.kind != fact.kind
            or a.unit != fact.unit
            or a.basis.evidence != b.evidence
            or Fraction(a.value) != number(fact.value)
        ):
            return result(rule, key, "SCENARIO_INPUT_MISMATCH", role, fail=True)
    if not scenario.required and not scenario.observed and not scenario.ordered:
        return result(rule, key, "NO_ASSUMPTIONS", status="N/A")
    missing = set(scenario.observed) - set(scenario.required)
    docs = documents(ctx)
    for name, limit in scenario.required.items():
        if (
            limit.minimum is not None
            and limit.maximum is not None
            and limit.minimum > limit.maximum
        ):
            raise ValueError("Invalid scenario bounds")
        a = scenario.observed.get(name)
        if not a:
            missing.add(name)
            continue

        def fail(code, name=name):
            return result(rule, key, code, name, fail=True)

        if a.disclosed is False:
            return fail("UNDISCLOSED")
        if a.kind and a.kind != limit.kind:
            return fail("WRONG_ASSUMPTION_KIND")
        if a.unit and a.unit != limit.unit:
            return fail("SCENARIO_UNIT")
        if (
            not a.disclosed
            or not a.kind
            or not a.unit
            or a.value is None
            or not a.basis
            or not a.basis.matches(docs)
            or not limit.allowed_sources
        ):
            missing.add(name)
        elif a.basis.evidence not in limit.allowed_sources:
            return fail("SOURCE_NOT_ALLOWED")
        elif not semantic and a.basis not in limit.reviewed_basis:
            missing.add(name)
        if (
            a.value is not None
            and a.unit == limit.unit
            and (
                (limit.minimum is not None and a.value < limit.minimum)
                or (limit.maximum is not None and a.value > limit.maximum)
            )
        ):
            return fail("OUTSIDE_SCENARIO")
    for lo, hi in scenario.ordered:
        a, b = scenario.observed.get(lo), scenario.observed.get(hi)
        if (
            not a
            or not b
            or None in (a.value, b.value)
            or not a.unit
            or a.unit != b.unit
        ):
            missing.update([lo, hi])
        elif a.value > b.value:
            return result(
                rule, key, "INCONSISTENT_SCENARIOS", f"{lo} > {hi}", fail=True
            )
    if missing:
        return result(rule, key, "BASIS_REQUIRED", ", ".join(sorted(missing)))
    return result(rule, key)
