"""Common economic and accounting constraints over normalized role bindings."""

from collections import defaultdict

from ..facts import factor, numeric, period, units
from .core import Issue, require


def values_for(c, fs, required):
    require(
        set(c.inputs) == set(required) and all(i in fs for i in c.inputs.values()),
        "INPUT_SET_INCOMPLETE_OR_EXTRA",
    )
    facts = {k: fs[c.inputs[k]] for k in required}
    values = {k: numeric(f) for k, f in facts.items()}
    require(None not in values.values(), "NUMERIC_INPUT_REQUIRED")
    return facts, values


def unique(claim):
    ids = list(claim.calculation.inputs.values())
    require(len(set(ids)) == len(ids), "DUPLICATE_INPUT_ROLE", True)
    fields = [(b.evidence, b.field) for i in ids if (b := claim.bindings.get(i))]
    require(len(fields) == len(set(fields)), "DUPLICATE_SOURCE_FIELD", True)


def economic(spec, inputs, facts):
    for key, role in inputs.items():
        f = facts[key]
        require(f.concept, "INPUT_ROLE_UNKNOWN")
        require(f.concept == (role.concept or key), "WRONG_INPUT_ROLE", True)
        for field in ("tax", "ownership", "kind"):
            expected = getattr(role, field)
            if expected:
                actual = getattr(f, field)
                require(actual, field.upper() + "_BASIS_REQUIRED")
                require(actual == expected, field.upper() + "_BASIS_MISMATCH", True)
        if f.concept in (
            "ebit",
            "ebitda",
            "adjusted_ebitda",
            "gross_profit",
            "operating_income",
        ):
            require(f.tax != "post", "PRE_TAX_EARNINGS_REQUIRED", True)
        if f.concept in (
            "net_income",
            "common_net_income",
            "diluted_eps",
            "nopat",
            "fcfe",
            "fcff",
        ):
            require(f.tax != "pre", "POST_TAX_REQUIRED", True)
        if f.concept in ("fcff", "enterprise_value", "wacc"):
            require(f.ownership != "equity", "FIRM_MEASURE_REQUIRED", True)
        if f.concept in ("fcfe", "equity_value", "cost_of_equity"):
            require(f.ownership != "firm", "EQUITY_MEASURE_REQUIRED", True)
        if f.concept in ("ebitda", "ebit", "adjusted_ebitda") and f.measure:
            require(
                f.measure
                == ("adjusted" if f.concept == "adjusted_ebitda" else "reported"),
                "EARNINGS_BASIS_MISMATCH",
                True,
            )
    if not spec.mixed:
        require(
            len({f.kind for f in facts.values() if f.kind != "assumption"}) <= 1,
            "HISTORICAL_FORECAST_MISMATCH",
            True,
        )
    if spec.prices:
        require(all(f.prices for f in facts.values()), "PRICE_BASIS_REQUIRED")
    require(
        len({f.prices for f in facts.values() if f.prices}) <= 1,
        "REAL_NOMINAL_MISMATCH",
        True,
    )


def dimensions(spec, inputs, facts, output):
    for key, role in inputs.items():
        f = facts[key]
        require(factor(f), "BASIS_UNKNOWN")
        require(units[f.unit][0] == role.dim, "WRONG_INPUT_DIMENSION", True)
    require(factor(output), "OUTPUT_UNIT_UNKNOWN")
    require(units[output.unit][0] == spec.output, "WRONG_OUTPUT_DIMENSION", True)
    currencies = {f.currency for f in [*facts.values(), output] if f.currency}
    require(len(currencies) <= 1, "FX_BASIS_REQUIRED")


def _result_party(ctx, spec, parties):
    """An input role is evidence of identity, not permission to own every result."""
    c = ctx.claim.calculation
    out = c.result
    entity = ctx.aliases.get(out.entity, out.entity)
    if len(parties) == 1:
        role, owner = next(iter(parties.items()))
        if role and out.role:
            require(out.role == role, "WRONG_RESULT_PARTY", True)
        if out.entity:
            require(entity == owner, "OUTPUT_ENTITY_MISMATCH", True)
        return

    require(spec.output_roles, "OUTPUT_ROLE_POLICY_REQUIRED")
    allowed = {role: parties[role] for role in spec.output_roles if role in parties}
    if spec.additional_participants:
        # Only the reviewer's calculation policy can introduce an extra identity.
        # It cannot remap an already evidenced buyer or target.
        for role, name in c.output_participants.items():
            require(role.strip() and name.strip(), "PARTICIPANT_POLICY_INCOMPLETE")
            participant = ctx.aliases.get(name, name)
            require(
                role not in parties or parties[role] == participant,
                "PARTICIPANT_POLICY_CONFLICT",
                True,
            )
            allowed[role] = participant
    if out.role and out.role not in allowed:
        if spec.additional_participants:
            raise Issue("OUTPUT_PARTICIPANT_UNCONFIRMED")
        raise Issue("WRONG_RESULT_PARTY", fail=True)
    require(out.entity and out.entity.strip(), "OUTPUT_ENTITY_REQUIRED")
    if out.role:
        require(entity == allowed[out.role], "OUTPUT_PARTY_MISMATCH", True)
    else:
        # Unique attribution can be inferred from a known identity. An unfamiliar
        # party to a mixed offer needs independent confirmation of its role.
        matches = sum(owner == entity for owner in allowed.values())
        if not matches and not spec.additional_participants:
            raise Issue("OUTPUT_ENTITY_MISMATCH", fail=True)
        require(matches == 1, "OUTPUT_PARTICIPANT_UNCONFIRMED")


def _basis(label):
    return "TTM" if label == "LTM" else label


def measurement(c, point, flow):
    """Check the stock observation and the measurement window independently."""
    out = c.result
    if c.valuation_date:
        require(c.valuation_date == point.end, "VALUATION_DATE_MISMATCH", True)
    for fact in (out, point, flow):
        if fact.measurement_period:
            require(
                _basis(fact.measurement_period) == _basis(flow.period),
                "MEASUREMENT_PERIOD_MISMATCH",
                True,
            )
    if not (out.period or out.start or out.end):
        return
    require(period(out), "OUTPUT_PERIOD_REQUIRED")
    if out.period == "instant":
        require(out.end == point.end, "OUTPUT_DATE_MISMATCH", True)
        return
    if out.period == "Q" and flow.period != "Q":
        # A quarter label alone could mean a reporting date or three months
        # of earnings. Do not infer an annual denominator from a shared end.
        require(out.end == point.end, "OUTPUT_DATE_MISMATCH", True)
        require(89 <= (out.end - out.start).days + 1 <= 98, "QUARTER_LENGTH_REVIEW")
        require(out.measurement_period, "QUARTER_MEASUREMENT_BASIS_REQUIRED")
        return
    require(
        (out.start, out.end) == (flow.start, flow.end),
        "OUTPUT_MEASUREMENT_WINDOW_MISMATCH",
        True,
    )
    require(_basis(out.period) == _basis(flow.period), "MEASUREMENT_BASIS_REVIEW")


def consistency(ctx, spec, inputs, facts, values):
    c = ctx.claim.calculation
    output = c.result
    dimensions(spec, inputs, facts, output)
    economic(spec, inputs, facts)
    parties = {}
    classes = defaultdict(set)
    scopes = set()
    for key, role in inputs.items():
        f = facts[key]
        require(period(f) and f.entity and f.scope, "BASIS_UNKNOWN")
        if f.period in ("FY", "CY", "TTM", "LTM"):
            require(
                364 <= (f.end - f.start).days + 1 <= 371, "STUB_PERIOD_POLICY_REQUIRED"
            )
        if f.period == "Q":
            require(89 <= (f.end - f.start).days + 1 <= 98, "QUARTER_LENGTH_REVIEW")
        if f.period == "YTD":
            require((f.end - f.start).days < 371, "YTD_LENGTH_REVIEW")
        if role.time != "any":
            require(
                (role.time == "instant") == (f.period == "instant"),
                "STOCK_FLOW_MISMATCH",
                True,
            )
        if role.party:
            require(f.role, "PARTY_REQUIRED")
            require(f.role == role.party, "WRONG_PARTY", True)
        entity = ctx.aliases.get(f.entity, f.entity)
        require(
            parties.setdefault(role.party, entity) == entity, "ENTITY_MISMATCH", True
        )
        scopes.add(f.scope)
        if role.share:
            require(f.share_class, "SHARE_CLASS_REQUIRED")
        if f.share_class:
            classes[role.party].add(f.share_class)
    require(len(scopes) == 1, "SCOPE_MISMATCH", True)
    if "buyer" in parties and "target" in parties:
        require(parties["buyer"] != parties["target"], "PARTIES_NOT_DISTINCT", True)
    _result_party(ctx, spec, parties)
    require(all(len(v) <= 1 for v in classes.values()), "SHARE_CLASS_MISMATCH", True)
    if spec.period == "same":
        require(len({period(f) for f in facts.values()}) == 1, "PERIOD_MISMATCH", True)
    elif spec.period == "end":
        require(
            len({period(f) for f in facts.values() if f.period != "instant"}) <= 1
            and len({f.end for f in facts.values()}) == 1,
            "PERIOD_MISMATCH",
            True,
        )
        point = next(f for f in facts.values() if f.period == "instant")
        flow = next(f for f in facts.values() if f.period != "instant")
        measurement(c, point, flow)
    if spec.check:
        spec.check(c, facts, values)
    if output.concept:
        require(
            output.concept in (spec.id, spec.concept or spec.id),
            "OUTPUT_CONCEPT_MISMATCH",
            True,
        )
    if output.measure and spec.id in ("ebit", "ebitda", "adjusted_ebitda"):
        require(
            output.measure
            == ("adjusted" if spec.id == "adjusted_ebitda" else "reported"),
            "OUTPUT_MEASURE_MISMATCH",
            True,
        )
    if (
        c.valuation_date
        and spec.period == "same"
        and all(f.period == "instant" for f in facts.values())
    ):
        require(
            next(iter(facts.values())).end == c.valuation_date,
            "VALUATION_DATE_MISMATCH",
            True,
        )
    if output.scope:
        require(output.scope in scopes, "OUTPUT_SCOPE_MISMATCH", True)
    if output.share_class and len(classes) == 1:
        require(
            output.share_class in next(iter(classes.values())),
            "OUTPUT_SHARE_CLASS_MISMATCH",
            True,
        )
    if output.prices:
        require(
            all(not f.prices or f.prices == output.prices for f in facts.values()),
            "OUTPUT_PRICE_BASIS_MISMATCH",
            True,
        )
    if output.concept and output.kind == "historical":
        require(
            not any(f.kind == "forecast" for f in facts.values()),
            "FORECAST_RESULT_BASIS_REQUIRED",
        )
    if output.ownership and (spec.concept or spec.id) in (
        "enterprise_value",
        "terminal_value",
        "wacc",
        "fcff",
    ):
        require(output.ownership == "firm", "OUTPUT_OWNERSHIP_MISMATCH", True)
    if output.ownership and (spec.concept or spec.id) in (
        "equity_value",
        "cost_of_equity",
        "fcfe",
    ):
        require(output.ownership == "equity", "OUTPUT_OWNERSHIP_MISMATCH", True)
    if output.tax and spec.id in ("wacc", "after_tax_cost_of_debt", "fcff", "fcfe"):
        require(output.tax == "post", "OUTPUT_TAX_MISMATCH", True)
    if output.tax and spec.id in ("ebit", "ebitda", "adjusted_ebitda"):
        require(output.tax == "pre", "OUTPUT_TAX_MISMATCH", True)
    if output.period or output.end or output.start:
        require(period(output), "OUTPUT_PERIOD_REQUIRED")
        if spec.period == "same":
            require(
                period(output) == period(next(iter(facts.values()))),
                "OUTPUT_PERIOD_MISMATCH",
                True,
            )
