"""Registry-backed PCE rules. Arithmetic alone establishes no financial basis."""

from .facts import Precision, block, compare, factor, numeric, result, source_for
from .registry import REGISTRY, definition
from .registry.arithmetic import calculate
from .registry.consistency import consistency, dimensions, economic, unique, values_for
from .registry.core import Issue, require

# Compatibility views for clients using the original six definitions.
FORMULAS = {k: tuple(s.inputs) for k, s in REGISTRY.items()}
OUTPUT = {k: s.output for k, s in REGISTRY.items()}


def roles(c):
    try:
        return list(definition(c)[1])
    except Issue:
        # Invalid policy must reach a rule callback, never break target planning.
        return list(FORMULAS.get(c.formula, ())) or sorted(c.inputs)


def expression(c):
    return definition(c)[0].canonical(c)


def recompute(c, fs):
    """Normalized arithmetic API. No certification or sourcing implied."""
    try:
        spec, required = definition(c)
        _, values = values_for(c, fs, required)
        return calculate(spec, c, values)
    except Issue:
        return None


def _observed(c, spec, required):
    require(c.observed and c.observed.strip(), "FORMULA_UNOBSERVED")
    raw = "".join(c.observed.split())
    expected = "".join(spec.canonical(c).split())
    if raw == expected:
        return
    require(raw not in spec.wrong, "WRONG_FORMULA", True)
    if len(required) == 2:
        a, b = required
        if expected == f"({a}-{b})/{b}":
            if raw == f"{a}/{b}-1":
                return
            require(
                raw not in (f"({a}-{b})/{a}", f"({b}-{a})/{b}", f"{a}/{b}"),
                "WRONG_FORMULA",
                True,
            )
        if expected == f"{a}/{b}":
            require(raw != f"{b}/{a}", "INVERTED_RATIO", True)
        if expected == f"{a}-{b}":
            require(raw not in (f"{a}+{b}", f"{b}-{a}"), "WRONG_FORMULA", True)
    if c.adjustments:
        for name in c.adjustments:
            sign = "+" if c.adjustments[name] == 1 else "-"
            other = "-" if sign == "+" else "+"
            require(
                raw != expected.replace(sign + name, other + name, 1),
                "WRONG_ADJUSTMENT_SIGN",
                True,
            )
    raise Issue("UNRECOGNIZED_FORMULA")


def _input(ctx, key, previous, role):
    c = ctx.claim.calculation
    fid = c.inputs.get(key)
    require(fid in ctx.claim.facts, "INPUT_MISSING")
    f = ctx.claim.facts[fid]
    require(f.concept, "INPUT_ROLE_UNKNOWN")
    require(f.concept == (role.concept or key), "WRONG_INPUT_ROLE", True)
    if key == "unaffected_price":
        require(c.baseline and f.end, "BASELINE_REQUIRED")
        require(f.end == c.baseline, "WRONG_BASELINE_DATE", True)
    deps = [
        r
        for r in previous
        if r.target == fid
        and r.rule in ("F2", "F3", "F5", "F6", "T4.1")
        and r.status != "N/A"
    ]
    bad = [r for r in deps if r.verdict != "PASS"]
    if bad:
        return block("C2", key, bad)
    require(len({r.rule for r in deps}) == 5, "INPUT_UNCHECKED")
    if not any(r.rule == "T4.1" and r.code == "VERIFIED_DERIVATION" for r in deps):
        _, s = source_for(ctx, fid)
        require(
            not f.approximate and s and numeric(s) == numeric(f),
            "ROUNDED_INPUT_POLICY_REQUIRED",
        )
    return result("C2", key)


def calculation(ctx, rule, key, previous):
    c = ctx.claim.calculation
    try:
        require(c and (c.definition_source or "").strip(), "DEFINITION_REQUIRED")
        spec, required = definition(c)
        if rule == "C4":
            _observed(c, spec, required)
            return result(rule, key)
        if rule == "C2":
            unique(ctx.claim)
            require(key in required, "INPUT_MISSING")
            require(c.inputs.keys() <= required.keys(), "UNEXPECTED_INPUT")
            return _input(ctx, key, previous, required[key])
        require(
            set(c.inputs) == set(required)
            and all(i in ctx.claim.facts for i in c.inputs.values()),
            "INPUT_SET_INCOMPLETE_OR_EXTRA",
        )
        if rule in ("C7", "C7.1"):
            prerequisites = ("C2", "C6", "C3") if rule == "C7" else ("C4",)
            bad = [
                r
                for r in previous
                if r.rule in prerequisites and r.verdict != "PASS" and r.status != "N/A"
            ]
            if bad:
                return block(rule, key, bad)
        facts, values = values_for(c, ctx.claim.facts, required)
        if rule == "C6":
            consistency(ctx, spec, required, facts, values)
            return result(rule, key)
        if rule == "C1":
            unique(ctx.claim)
            economic(spec, required, facts)
            calculate(spec, c, values)
            return result(rule, key)
        dimensions(spec, required, facts, c.result)
        value = calculate(spec, c, values, arithmetic_only=rule == "C7.1")
        policy = ctx.precision.get(c.formula, Precision())
        if (
            spec.numerical_root
            and policy.mode == "exact"
            and value.denominator > 10**30
        ):
            return result(rule, key, "NUMERICAL_ROUNDING_REQUIRED")
        return compare(rule, key, c.result, value / factor(c.result), policy)
    except Issue as exc:
        return result(rule, key, exc.code, fail=exc.fail)
