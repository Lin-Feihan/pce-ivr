"""Comparisons over curated fields. Never infer entity, period or scope from prose."""

import re
from fractions import Fraction as Q

from .models import Precision, VerificationResult


def result(
    rule,
    key,
    code="OK",
    feedback="",
    *,
    fail=False,
    status="COMPLETED",
    expected=None,
    root=None,
):
    verdict = (
        None
        if status != "COMPLETED"
        else "PASS"
        if code == "OK"
        else "FAIL"
        if fail
        else "UNRESOLVED"
    )
    return VerificationResult(
        rule=rule,
        target=key,
        code=code,
        status=status,
        verdict=verdict,
        feedback=feedback or code.replace("_", " ").lower(),
        expected=expected,
        root=root
        or ([] if verdict == "PASS" or status == "N/A" else [rule + ":" + key]),
    )


def block(rule, key, rows):
    return result(
        rule,
        key,
        "DEPENDENCY",
        status="BLOCKED",
        root=sorted({x for r in rows for x in r.root}),
    )


def number(s):
    if not s:
        return None
    s = s.strip().replace("−", "-")
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    if len(s) > 100 or not re.fullmatch(
        r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", s
    ):
        return None
    if neg and s[0] in "+-":
        return None
    return Q(s.replace(",", "")) * (-1 if neg else 1)


units = {
    "money": ("money", 1),
    "per_share": ("per_share", 1),
    "count": ("count", 1),
    "years": ("years", 1),
    "days": ("days", 1),
    "percent": ("ratio", 100),
    "ratio": ("ratio", 1),
    "pp": ("delta", 100),
    "bps": ("delta", 10000),
    "multiple": ("multiple", 1),
}
scales = {"one": 1, "thousand": 1000, "million": 10**6, "billion": 10**9}


def factor(f):
    if f.unit not in units:
        return None
    dim, d = units[f.unit]
    if dim in ("money", "per_share") and not f.currency:
        return None
    if dim not in ("money", "count") and f.scale != "one":
        return None
    return Q(scales[f.scale], d)


def numeric(f):
    v = number(f.value)
    return v * factor(f) if v is not None and factor(f) else None


def rounded(v, p):
    if p.mode == "exact":
        return v
    k = 10**p.places
    if p.mode == "half_even":
        return Q(round(v * k), k)
    return Q((1 if v >= 0 else -1) * int(abs(v) * k + Q(1, 2)), k)


def render(v):
    for n in range(37):
        a = v * 10**n
        if a.denominator == 1:
            s = str(abs(int(a))).zfill(n + 1)
            return ("-" if v < 0 else "") + (s[:-n] + "." + s[-n:] if n else s)
    return None


def direction(v):
    return "increase" if v > 0 else "decrease" if v < 0 else "flat"


def compare(rule, key, f, v, p, source=None):
    def out(*a, **kw):
        return result(rule, key, *a, **kw)

    actual = number(f.value)
    if actual is None:
        return out("MISSING_OR_INVALID_VALUE")
    if (f.approximate and (not p.allow_approx or p.mode == "exact")) or (
        source and source.approximate
    ):
        return out("PRECISION_POLICY_REQUIRED")
    if source and source.disclosed_places is not None:
        step = Q(1, 10**source.disclosed_places) * factor(source) / factor(f)
        places = (
            p.places
            if p.mode != "exact"
            else len(f.value.rstrip(")").partition(".")[2])
        )
        if Q(1, 10**places) < step:
            return out("INSUFFICIENT_DISCLOSURE_PRECISION")
    wanted = rounded(v, p)
    if wanted == 0 and v and f.direction:
        return out("DIRECTION_BELOW_PRECISION")
    if actual * v < 0 or (f.direction and f.direction != direction(v)):
        return out(
            "DIRECTION_MISMATCH",
            f"Restore {direction(v)} and {render(wanted) or wanted}",
            fail=True,
            expected=render(wanted),
        )
    if actual != wanted:
        return out(
            "VALUE_MISMATCH",
            f"Expected {render(wanted) or wanted} in reported units",
            fail=True,
            expected=render(wanted),
        )
    return out(expected=render(wanted))


def period(f):
    if not f.period or not f.end:
        return None
    if f.period == "instant":
        if f.start and f.start != f.end:
            return None
        return f.period, None, f.end
    if not f.start or f.start > f.end:
        return None
    return f.period, f.start, f.end


def source_for(ctx, key):
    b = ctx.claim.bindings.get(key)
    e = ctx.evidence.get(b.evidence) if b else None
    return e, e.facts.get(b.field) if e else None


def fact(ctx, key, rule, previous):
    f = ctx.claim.facts[key]
    b = ctx.claim.bindings.get(key)
    e, s = source_for(ctx, key)

    def out(*a, **kw):
        return result(rule, key, *a, **kw)

    if (
        not s
        or not (e.verified_by or "").strip()
        or e.independent is not True
        or not e.source.strip()
    ):
        return out("INDEPENDENT_SOURCE_REQUIRED")

    def mismatch(code):
        return (
            out(code, fail=True)
            if b.attribution_confirmed
            else out("UNCONFIRMED_ATTRIBUTION")
        )

    def canon(entity):
        return ctx.aliases.get(entity, entity)

    if rule == "F3":
        if not f.entity or not s.entity:
            return out("ENTITY_UNKNOWN")
        if canon(f.entity) != canon(s.entity):
            return mismatch("ENTITY_MISMATCH")
        if f.role != s.role:
            if not f.role or not s.role:
                return out("ROLE_UNKNOWN")
            return mismatch("ROLE_MISMATCH")
        return out()
    if rule == "F5":
        if not period(f) or not period(s):
            return out("PERIOD_UNKNOWN")
        return out() if period(f) == period(s) else mismatch("PERIOD_MISMATCH")
    if rule == "F6":
        if not factor(f) or not factor(s):
            return out("UNIT_UNKNOWN")
        if units[f.unit][0] != units[s.unit][0]:
            return mismatch("DIMENSION_MISMATCH")
        if f.currency != s.currency:
            return out("FX_BASIS_REQUIRED")
        if (
            f.scale != s.scale
            and number(f.value) is not None
            and number(f.value) == number(s.value) != 0
            and f.concept
            and f.scope
            and f.entity
            and period(f)
            and f.role == s.role
            and f.concept == s.concept
            and f.scope == s.scope
            and period(f) == period(s)
            and canon(f.entity) == canon(s.entity)
        ):
            return mismatch("SCALE_MISMATCH")
        return out()
    bad = [
        r
        for r in previous
        if r.target == key and r.rule in ("F3", "F5", "F6") and r.verdict != "PASS"
    ]
    if bad:
        return block(rule, key, bad)
    if not f.concept or not f.scope or (f.concept, f.scope) != (s.concept, s.scope):
        return out("CONCEPT_OR_SCOPE_NOT_CONFIRMED")
    for attr in (
        "kind",
        "share_class",
        "tax",
        "prices",
        "ownership",
        "measure",
        "measurement_period",
    ):
        if getattr(f, attr) != getattr(s, attr):
            return out("INPUT_BASIS_UNCONFIRMED", attr)
    if numeric(s) is None:
        return out("SOURCE_VALUE_MISSING")
    if s.direction and s.direction != direction(numeric(s)):
        return out("SOURCE_CONFLICT")
    return compare(
        rule,
        key,
        f,
        numeric(s) / factor(f),
        ctx.precision.get(f.concept, Precision()),
        s,
    )
