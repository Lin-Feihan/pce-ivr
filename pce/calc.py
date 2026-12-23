"""Named definitions, not general algebra or valuation advice."""

from .facts import (
    Precision,
    block,
    compare,
    factor,
    numeric,
    period,
    result,
    source_for,
    units,
)

# Input roles are also the required canonical accounting concepts.
FORMULAS = {
    "premium": ("offer_price", "unaffected_price"),
    "growth": ("current_revenue", "prior_revenue"),
    "net_margin": ("net_income", "revenue"),
    "ev_ebitda": ("enterprise_value", "ebitda"),
    "to_ev": ("equity_value",),
    "to_equity": ("enterprise_value",),
}
OUTPUT = {
    "premium": "ratio",
    "growth": "ratio",
    "net_margin": "ratio",
    "ev_ebitda": "multiple",
    "to_ev": "money",
    "to_equity": "money",
}


def roles(c):
    return list(FORMULAS.get(c.formula, ())) + (
        sorted(c.adjustments or {}) if c.formula in ("to_ev", "to_equity") else []
    )


def expression(c):
    return {
        "premium": "(offer_price-unaffected_price)/unaffected_price",
        "growth": "(current_revenue-prior_revenue)/prior_revenue",
        "net_margin": "net_income/revenue",
        "ev_ebitda": "enterprise_value/ebitda",
    }.get(c.formula) or (
        FORMULAS[c.formula][0]
        + "".join(
            ("+" if c.adjustments[k] > 0 else "-") + k
            for k in sorted(c.adjustments or {})
        )
    )


def recompute(c, fs):
    values = [numeric(fs[c.inputs[k]]) for k in roles(c)]
    if None in values:
        return None
    a, *rest = values
    if c.formula in ("to_ev", "to_equity"):
        return a + sum(
            v * c.adjustments[k] for k, v in zip(sorted(c.adjustments), rest)
        )
    b = rest[0]
    if b <= 0:
        return None
    return (a - b) / b if c.formula in ("premium", "growth") else a / b


def calculation(ctx, rule, key, previous):
    c = ctx.claim.calculation
    fs = ctx.claim.facts

    def out(*a, **kw):
        return result(rule, key, *a, **kw)

    if not c or c.formula not in FORMULAS or not (c.definition_source or "").strip():
        return out("DEFINITION_REQUIRED")
    bridge = c.formula in ("to_ev", "to_equity")
    if bridge and (
        not c.adjustments
        or not c.adjustments_complete
        or set(c.adjustments) & set(FORMULAS[c.formula])
    ):
        return out("COMPLETE_SIGNED_BRIDGE_REQUIRED")
    if rule == "C4":
        if not c.observed:
            return out("FORMULA_UNOBSERVED")
        raw = "".join(c.observed.split())
        if raw == expression(c):
            return out()
        # Only reject documented non-equivalent forms. Unknown notation needs review.
        if c.formula in ("premium", "growth"):
            a, b = roles(c)
            if raw in (f"({a}-{b})/{a}", f"({b}-{a})/{b}", f"{a}/{b}"):
                return out("WRONG_FORMULA", "Use " + expression(c), fail=True)
        elif not bridge and raw == "/".join(reversed(roles(c))):
            return out("INVERTED_RATIO", fail=True)
        return out("UNRECOGNIZED_FORMULA")
    if rule == "C2" and len(set(c.inputs.values())) != len(c.inputs):
        return out(
            "DUPLICATE_INPUT_ROLE", fail=True, root=["duplicate:" + ctx.claim.id]
        )
    if rule == "C2":
        fid = c.inputs.get(key)
        if fid not in fs:
            return out("INPUT_MISSING")
        f = fs[fid]
        concept = "revenue" if key in ("current_revenue", "prior_revenue") else key
        if not f.concept:
            return out("INPUT_ROLE_UNKNOWN")
        if f.concept != concept:
            return out("WRONG_INPUT_ROLE", fail=True)
        if key == "unaffected_price":
            if not c.baseline or not f.end:
                return out("BASELINE_REQUIRED")
            if f.end != c.baseline:
                return out("WRONG_BASELINE_DATE", fail=True)
        deps = [
            r
            for r in previous
            if r.target == fid
            and r.rule in ("F2", "F3", "F5", "F6", "T4.1")
            and r.status != "N/A"
        ]
        if any(r.verdict != "PASS" for r in deps):
            return block(rule, key, [r for r in deps if r.verdict != "PASS"])
        if not deps:
            return out("INPUT_UNCHECKED")
        _, s = source_for(ctx, fid)
        if f.approximate or not s or numeric(s) != numeric(f):
            return out("ROUNDED_INPUT_POLICY_REQUIRED")
        return out()
    if set(c.inputs) != set(roles(c)) or any(k not in fs for k in c.inputs.values()):
        return out("INPUT_SET_INCOMPLETE_OR_EXTRA")
    inputs = [fs[c.inputs[k]] for k in roles(c)]
    if rule == "C6":
        dim = "per_share" if c.formula == "premium" else "money"
        if any(
            not factor(f) or not period(f) or not f.entity or not f.scope
            for f in inputs
        ):
            return out("BASIS_UNKNOWN")
        if any(units[f.unit][0] != dim for f in inputs):
            return out("WRONG_INPUT_DIMENSION", fail=True)
        if (
            len({ctx.aliases.get(f.entity, f.entity) for f in inputs}) != 1
            or len({f.scope for f in inputs}) != 1
        ):
            return out("BASIS_MISMATCH", fail=True)
        if len({f.currency for f in inputs}) != 1:
            return out("FX_BASIS_REQUIRED")
        a, b = inputs[:2]
        if c.formula == "growth":
            if a.period != b.period or a.period == "instant" or a.start <= b.end:
                return out("GROWTH_PERIOD_MISMATCH", fail=True)
            if (a.end - a.start) != (b.end - b.start):
                return out("DURATION_POLICY_REQUIRED")
        elif c.formula == "net_margin":
            if period(a) != period(b) or a.period == "instant":
                return out("MARGIN_PERIOD_MISMATCH", fail=True)
        elif c.formula == "ev_ebitda":
            if a.period != "instant" or b.period == "instant":
                return out("EV_FLOW_MISMATCH", fail=True)
            if a.end != b.end:
                return out("VALUATION_DATE_POLICY_REQUIRED")
        elif any(f.period != "instant" for f in inputs) or (
            bridge and len({f.end for f in inputs}) != 1
        ):
            return out("PRICE_OR_BRIDGE_DATES", fail=True)
        if not factor(c.result):
            return out("OUTPUT_UNIT_UNKNOWN")
        if units[c.result.unit][0] != OUTPUT[c.formula]:
            return out("WRONG_OUTPUT_DIMENSION", fail=True)
        if bridge and c.result.currency != a.currency:
            return out("FX_BASIS_REQUIRED")
        return out()
    deps = [
        r
        for r in previous
        if r.rule in (("C2", "C6") if rule == "C7" else ("C4",)) and r.verdict != "PASS"
    ]
    if deps:
        return block(rule, key, deps)
    if not factor(c.result) or units[c.result.unit][0] != OUTPUT[c.formula]:
        return out("OUTPUT_UNIT_UNKNOWN")
    if rule == "C7.1" and len({(f.currency, f.unit) for f in inputs}) != 1:
        return out("INCOMPARABLE_UNITS")
    value = recompute(c, fs)
    if value is None:
        return out("UNDEFINED_OR_UNSUPPORTED_BASE")
    return compare(
        rule,
        key,
        c.result,
        value / factor(c.result),
        ctx.precision.get(c.formula, Precision()),
    )
