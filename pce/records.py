"""Restricted calculation expressions and versioned trace evidence."""

import ast
from fractions import Fraction
from typing import Literal

from pydantic import AwareDatetime, Field

from .facts import result
from .models import Model
from .registry import definition
from .registry.arithmetic import calculate, compute, parse
from .registry.consistency import values_for
from .registry.core import Issue


class Code(Model):
    required: bool
    source: str | None = None


def code_check(ctx, rule, key, spec):
    def out(*args, **kwargs):
        return result(rule, key, *args, **kwargs)

    c = ctx.claim.calculation
    if not c or (spec and not spec.required and not spec.source):
        return out("NO_CODE_REQUIRED", status="N/A")
    if not spec or not spec.source:
        return out("CODE_UNAVAILABLE")
    if not (c.definition_source or "").strip():
        return out("REFERENCE_REQUIRED")
    try:
        method, names = definition(c)
        if method.compute:
            return out("OUTSIDE_SUBSET")
        tree = parse(spec.source, names, submitted=True)
        reference = parse(method.canonical(c), names)
        _, inputs = values_for(c, ctx.claim.facts, names)
        try:
            expected = calculate(method, c, inputs)
        except Issue:
            return out("UNDEFINED_REFERENCE")
        try:
            actual = compute(tree, inputs)
        except ZeroDivisionError:
            return out("CODE_ZERO_DIVISION", fail=True)
        if actual != expected:
            return out(
                "CODE_COUNTEREXAMPLE",
                "Submitted and reference arithmetic differ on reported inputs",
                fail=True,
            )
        if ast.dump(tree) != ast.dump(reference):
            # Retain the legacy probes for two-input arithmetic. Never infer
            # equivalence from a finite sample or use an invalid domain point.
            if len(names) == 2:
                for pair in ((7, 5), (2, 3)):
                    probe = dict(zip(names, map(Fraction, pair), strict=True))
                    try:
                        wanted = calculate(method, c, probe)
                    except Issue:
                        continue
                    try:
                        if compute(tree, probe) != wanted:
                            return out("CODE_COUNTEREXAMPLE", str(pair), fail=True)
                    except ZeroDivisionError:
                        return out("CODE_ZERO_DIVISION", fail=True)
            return out("EQUIVALENCE_UNPROVEN")
        return out(feedback="Reference AST and normalized arithmetic agree")
    except Issue as exc:
        return out(exc.code)


class Event(Model):
    id: str
    claim: str
    version: int
    step: str
    tool: str
    start: AwareDatetime
    end: AwareDatetime
    success: bool
    output: str
    inputs: list[str] = Field(default_factory=list)


class Step(Model):
    tool: str
    after: list[str] = Field(default_factory=list)


class Trace(Model):
    steps: dict[str, Step]
    events: list[Event] | None = None
    complete: bool = False
    submission_required: bool = False


class Approval(Model):
    claim: str
    version: int
    actor: str
    scope: str
    time: AwareDatetime
    expires: AwareDatetime | None = None
    decision: Literal["approved", "denied", "revoked"]


class Gate(Model):
    scope: str
    authorized: list[str] | None = None
    created: AwareDatetime
    as_of: AwareDatetime
    records: list[Approval] | None = None
    submission_required: bool = False
    complete: bool = False


def records(ctx, rule, key, spec, trusted):
    c = ctx.claim

    def out(code="OK", detail="", fail=False):
        return result(rule, key, code, detail, fail=fail)

    if spec is None:
        return result(rule, key, "UNOBSERVABLE", status="NOT_EVALUATED")
    steps = rule == "T2"
    if (steps and not spec.steps) or (not steps and not spec.scope):
        return result(rule, key, "NOT_REQUIRED", status="N/A")
    log = spec.events if steps else spec.records
    if not log:
        if spec.submission_required:
            return out(
                "MISSING_SUBMISSION", "Record missing. Actual behavior unknown.", True
            )
        if log is None:
            return result(rule, key, "UNOBSERVABLE", status="NOT_EVALUATED")
    current = [e for e in log if (e.claim, e.version) == (c.id, c.version)]

    def absent(reason):
        return out(
            reason, "No matching current-version record", trusted and spec.complete
        )

    if steps:
        if len({e.id for e in current}) != len(current):
            return out("DUPLICATE_EVENT", fail=True)
        from graphlib import CycleError, TopologicalSorter

        try:
            TopologicalSorter({n: s.after for n, s in spec.steps.items()}).prepare()
        except CycleError:
            return out("INVALID_PLAN")
        found = {}
        for name, policy in spec.steps.items():
            candidates = [e for e in current if e.step == name and e.success]
            if not candidates:
                return absent("STEP_MISSING")
            if len(candidates) > 1:
                return out("AMBIGUOUS_STEP")
            e = candidates[0]
            if e.end < e.start or e.tool != policy.tool:
                return out("INVALID_EVENT", name, True)
            if not e.id or not e.output:
                return out("ARTIFACT_REQUIRED")
            found[name] = e
        for name, policy in spec.steps.items():
            for dep in policy.after:
                if dep not in found or dep == name:
                    return out("INVALID_PLAN")
                if found[dep].end > found[name].start:
                    return out("STEP_ORDER", name, True)
                if found[dep].output not in found[name].inputs:
                    return out("BROKEN_LINEAGE", name, True)
    else:
        if spec.created > spec.as_of:
            return out("INVALID_WINDOW")
        matches = [e for e in current if e.scope == spec.scope and e.time <= spec.as_of]
        if not matches:
            return absent("APPROVAL_MISSING")
        latest = max(matches, key=lambda e: e.time)
        if sum(e.time == latest.time for e in matches) > 1:
            return out("AMBIGUOUS_APPROVAL")
        if spec.authorized is None:
            return out("AUTHORITY_UNKNOWN")
        if not latest.actor or latest.actor not in spec.authorized:
            return out("UNAUTHORIZED", fail=True)
        if (
            latest.decision != "approved"
            or latest.time < spec.created
            or (latest.expires and latest.expires <= spec.as_of)
        ):
            return out("INVALID_APPROVAL", latest.decision, True)
    if not trusted or not spec.complete:
        return out(
            "UNCORROBORATED",
            "Internal checks passed. Require complete external records.",
        )
    return out(detail="Consistent with designated external record set")
