"""Shared deterministic policy for approved filing-local mappings."""

from .engine import REGISTRY, evaluate, repair
from .facts import block, period, result, source_for
from .models import CertificationProfile, Claim, Model

ORDER = ["F3", "F5", "F4", "F7"] + [
    k for k in REGISTRY if k not in ("F3", "F5", "F4", "F7")
]
DEFAULTS = {k: REGISTRY[k].model_copy(deep=True) for k in ORDER}
for key in ("F4", "F7"):
    DEFAULTS[key].active = True
    DEFAULTS[key].method = "D"
for key in ("F2", "C2", "C6"):
    DEFAULTS[key].dependencies += ["F4", "F7"]
for key in ("F2", "F4", "F7", "C2", "C6"):
    DEFAULTS[key].version = "xbrl-1.5"


class Input(Model):
    case_id: str
    claim: Claim
    profiles: list[CertificationProfile]
    max_repairs: int = 2


def verify(ctx, rule, key, rows, *, labels, parents, scopes):
    if rule in ("F4", "F7"):
        f = ctx.claim.facts.get(key)
        _, src = source_for(ctx, key)
        if not f or not src:
            return result(rule, key, "NO_BOUND_FACT")
        if (
            ctx.aliases.get(f.entity, f.entity) != ctx.aliases.get(src.entity, src.entity)
            or not period(f) or period(f) != period(src)
        ):
            return result(rule, key, "OUTSIDE_FILING_CONTEXT")
        direct = ctx.claim.bindings[key].attribution_confirmed
        if rule == "F4":
            canonical = labels.get(f.concept)
            if not canonical:
                return result(
                    rule,
                    key,
                    "DEFINITION_MISSING",
                    "Supply a supported definition and adjustments",
                )
            if canonical == src.concept:
                return result(
                    rule, key, feedback="Equivalent under filing-specific label mapping"
                )
            return result(
                rule,
                key,
                "CONCEPT_MISUSE" if direct else "CONCEPT_NOT_ESTABLISHED",
                f"Bound fact is {src.concept}, claim is {canonical}. Review the definition.",
                fail=direct,
            )
        if f.scope not in scopes:
            return result(
                rule, key, "SCOPE_UNKNOWN", "Unknown: supply matching scope evidence"
            )
        if f.scope == src.scope:
            return result(rule, key, feedback="Equivalent: " + src.scope)
        if parents.get(src.scope) == f.scope:
            relation = "Subset"
        elif parents.get(f.scope) == src.scope:
            relation = "Superset"
        else:
            return result(
                rule, key, "SCOPE_UNKNOWN", "No approved containment relationship"
            )
        return result(
            rule,
            key,
            "SCOPE_MISUSE" if direct else "SCOPE_NOT_ESTABLISHED",
            f"Evidence relative to claim: {relation}. Obtain matching coverage.",
            fail=direct,
        )
    derived = ctx.model_copy(deep=True)
    for f in derived.claim.facts.values():
        f.concept = labels.get(f.concept, f.concept)
    if rule in ("F2", "C2", "C6"):
        calc = ctx.claim.calculation
        ids = (
            {key}
            if rule == "F2"
            else (
                {calc.inputs.get(key)}
                if rule == "C2" and calc
                else set(calc.inputs.values())
                if calc
                else set()
            )
        )
        bad = [
            r
            for r in rows
            if r.rule in ("F4", "F7") and r.target in ids and r.verdict != "PASS"
        ]
        if bad:
            return block(rule, key, bad)
    return evaluate(derived, rule, key, rows)


def safe_repair(ctx, rows):
    if any(r.rule in ("F4", "F7") and r.verdict != "PASS" for r in rows):
        return None
    return repair(ctx, rows)
