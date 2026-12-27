"""Capital costs and end-of-year cash-flow methods. No market inputs are inferred."""

from fractions import Fraction
from math import lcm

from .core import Input, Issue, Spec, require

POINT = Input(time="instant")
RATE = Input("ratio", "instant")
WACC = Input("ratio", "instant", tax="post", ownership="firm", kind="assumption")
FCFF = Input(concept="fcff", kind="forecast", tax="post", ownership="firm")
OUTLAY = Input(time="instant", ownership="equity")
EQUITY_FLOW = Input(concept="net_equity_cash_flow", ownership="equity", tax="post")


def _capital(v):
    require(v["market_debt"] + v["market_equity"] > 0, "CAPITAL_REQUIRED")
    require(
        v["cost_of_equity"] > -1 and v["after_tax_cost_of_debt"] > -1,
        "INVALID_COST_OF_CAPITAL",
        True,
    )


def _cost_of_debt(v):
    require(v["pretax_cost_of_debt"] > -1, "INVALID_DEBT_RATE", True)


def _capm(v):
    require(v["risk_free_rate"] > -1, "INVALID_RISK_FREE_RATE", True)
    require(
        v["risk_free_rate"] + v["levered_beta"] * v["equity_risk_premium"] > -1,
        "INVALID_COST_OF_EQUITY",
        True,
    )


def _asof(c, f, v):
    require(c.valuation_date, "VALUATION_DATE_REQUIRED")
    require(
        all(x.end == c.valuation_date for x in f.values()),
        "VALUATION_DATE_MISMATCH",
        True,
    )


def _flows(c):
    require(
        set(c.schedules) == {"flows"} and 0 < len(c.schedules["flows"]) <= 64,
        "ANNUAL_FLOW_SCHEDULE_REQUIRED",
    )
    role = EQUITY_FLOW if c.formula in ("irr", "payback_period") else FCFF
    return dict.fromkeys(c.schedules["flows"], role)


def _annual(f):
    require(
        f.period in ("FY", "CY") and (f.end - f.start).days in (364, 365),
        "FULL_YEAR_REQUIRED",
    )


def _timeline(c, facts, values):
    end = c.valuation_date
    require(end, "VALUATION_DATE_REQUIRED")
    if c.result.end:
        require(
            c.result.period == "instant" and c.result.end == end,
            "RESULT_DATE_MISMATCH",
            True,
        )
    for key in ("wacc", "initial_outlay"):
        if key in facts:
            require(facts[key].end == end, "TIME_ZERO_MISMATCH", True)
    flows = [facts[k] for k in _flows(c)]
    for f in flows:
        _annual(f)
        require((f.start - end).days == 1, "FLOW_ORDER_OR_GAP", True)
        end = f.end
    require(len({f.kind for f in flows}) == 1, "MIXED_CASH_FLOW_BASIS", True)
    if "terminal_value" in facts:
        require(facts["terminal_value"].end == end, "TERMINAL_DATE_MISMATCH", True)


def _discounted(c):
    # Work backwards. At t=n the residual value is added once, before discounting.
    tail = "terminal_value" if c.formula == "dcf_ev" else ""
    for name in reversed(_flows(c)):
        tail = f"({name}{'+' + tail if tail else ''})/(1+wacc)"
    return tail + ("-initial_outlay" if c.formula == "npv" else "")


def _discount(v):
    require(v["wacc"] > -1, "INVALID_DISCOUNT_RATE", True)


def _terminal(c, facts, v):
    key = "terminal_fcff" if "terminal_fcff" in facts else "terminal_ebitda"
    flow = facts[key]
    _annual(flow)
    require(c.valuation_date, "VALUATION_DATE_REQUIRED")
    require(flow.start > c.valuation_date, "TERMINAL_YEAR_NOT_FORWARD", True)
    require(
        all(f.end == c.valuation_date for k, f in facts.items() if k != key),
        "TERMINAL_ASSUMPTION_DATE",
        True,
    )
    if c.result.end:
        require(
            c.result.period == "instant" and c.result.end == flow.end,
            "TERMINAL_DATE_MISMATCH",
            True,
        )


def _spread(v):
    _discount(v)
    require(-1 < v["perpetual_growth"] < v["wacc"], "INVALID_TERMINAL_GROWTH", True)


def _equity_flows(v):
    # values_for materializes in definition order, independent of JSON input order.
    return [x for k, x in v.items() if k != "initial_outlay"]


def _irr(v):
    flows = _equity_flows(v)
    require(all(x >= 0 for x in flows), "NONCONVENTIONAL_IRR_REVIEW")
    require(any(flows), "NO_IRR_ROOT")
    outlay = v["initial_outlay"]
    if len(flows) == 1:
        return flows[0] / outlay - 1
    # For positive growth factor x, sum(C_t/x^t) decreases strictly.
    # Clear denominators and evaluate the polynomial sign exactly at each midpoint.
    scale = lcm(outlay.denominator, *(x.denominator for x in flows))
    coeff = [int(scale * x) for x in [-outlay, *flows]]

    def sign(x):
        power = 1
        y = coeff[0]
        for amount in coeff[1:]:
            power *= x.denominator
            y = y * x.numerator + amount * power
        return y

    lo, hi = Fraction(0), max(Fraction(1), sum(flows) / outlay)
    if sign(hi) == 0:
        return hi - 1
    for _ in range(1024):
        mid = (lo + hi) / 2
        y = sign(mid)
        if y == 0:
            return mid - 1
        if y > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < Fraction(1, 10**70):
            # Recover exact simple rational returns, including display-rounding ties.
            candidate = mid.limit_denominator(10**30)
            if candidate > 0 and sign(candidate) == 0:
                return candidate - 1
            return mid - 1
    raise Issue("IRR_DID_NOT_CONVERGE")


def _payback(v):
    remaining = v["initial_outlay"]
    flows = _equity_flows(v)
    require(all(x >= 0 for x in flows), "NONCONVENTIONAL_PAYBACK")
    for years, cash in enumerate(flows):
        if cash >= remaining:
            return years + remaining / cash
        remaining -= cash
    raise Issue("NOT_RECOVERED_IN_HORIZON")


def _present(n, key, label, definition, extra, formula, limits):
    return Spec(
        n,
        key,
        label,
        definition,
        {"wacc": WACC, **extra},
        "money",
        formula,
        "Contiguous annual forecast FCFF from valuation_date, flat after-tax WACC, end-year timing. "
        + limits,
        period="custom",
        check=_timeline,
        expand=_flows,
        expression=_discounted,
        domain=_discount,
        nonnegative=("initial_outlay",) if key == "npv" else (),
        prices=True,
        mixed=True,
        complete=True,
        variant="year_end_fcff",
        repair=False,
        concept="enterprise_value" if key == "dcf_ev" else None,
    )


SPECS = [
    Spec(
        88,
        "wacc",
        "Weighted Average Cost of Capital",
        "Market-weighted required return on debt and common equity after the tax shield.",
        {
            "market_equity": POINT,
            "cost_of_equity": Input("ratio", "instant", ownership="equity"),
            "market_debt": POINT,
            "after_tax_cost_of_debt": Input("ratio", "instant", tax="post"),
        },
        "ratio",
        "(market_equity*cost_of_equity+market_debt*after_tax_cost_of_debt)/(market_equity+market_debt)",
        "Same valuation_date, nonnegative market weights and positive total capital. No preferred tranche or second tax shield.",
        nonnegative=("market_equity", "market_debt"),
        domain=_capital,
        check=_asof,
        variant="market_values",
    ),
    Spec(
        89,
        "cost_of_equity",
        "Cost of Equity (CAPM)",
        "Risk-free return plus compensation for systematic risk.",
        {
            "risk_free_rate": RATE,
            "levered_beta": RATE,
            "equity_risk_premium": Input("ratio", "instant", kind="assumption"),
        },
        "ratio",
        "risk_free_rate+levered_beta*equity_risk_premium",
        "At valuation_date. Levered beta is dimensionless. Match horizon and currency externally. No additional premia.",
        check=_asof,
        variant="capm",
        domain=_capm,
    ),
    Spec(
        90,
        "after_tax_cost_of_debt",
        "After-Tax Cost of Debt",
        "Borrowing cost net of the marginal tax shield.",
        {
            "pretax_cost_of_debt": Input("ratio", "instant", tax="pre"),
            "marginal_tax_rate": RATE,
        },
        "ratio",
        "pretax_cost_of_debt*(1-marginal_tax_rate)",
        "At valuation_date. Full immediate interest deductibility only.",
        check=_asof,
        wrong=("pretax_cost_of_debt*(1+marginal_tax_rate)",),
        fractions=("marginal_tax_rate",),
        variant="full_tax_shield",
        domain=_cost_of_debt,
    ),
    _present(
        91,
        "pv",
        "Present Value",
        "Value today of one or more future firm cash flows.",
        {},
        "sum(fcff[t]/(1+wacc)^t)",
        "No time-zero flow or residual.",
    ),
    _present(
        92,
        "npv",
        "Net Present Value",
        "Project value net of initial investment.",
        {"initial_outlay": Input(time="instant", ownership="firm")},
        "sum(fcff[t]/(1+wacc)^t)-initial_outlay",
        "Positive outlay magnitude. Include disposal proceeds in flows if applicable.",
    ),
    Spec(
        93,
        "terminal_growth",
        "Terminal Value — Perpetual Growth",
        "Continuing operating value at the final explicit year end.",
        {
            "terminal_fcff": FCFF,
            "perpetual_growth": Input("ratio", "instant", kind="assumption"),
            "wacc": WACC,
        },
        "money",
        "terminal_fcff*(1+perpetual_growth)/(wacc-perpetual_growth)",
        "Positive final-year FCFF. Grow once. Growth above −100% and below WACC. Both assumptions dated valuation_date.",
        wrong=(
            "terminal_fcff/(wacc-perpetual_growth)",
            "terminal_fcff*(1+perpetual_growth)/(wacc+perpetual_growth)",
        ),
        positive=("terminal_fcff",),
        period="custom",
        check=_terminal,
        domain=_spread,
        prices=True,
        variant="last_year_fcff",
        concept="terminal_value",
        repair=False,
    ),
    Spec(
        94,
        "terminal_multiple",
        "Terminal Value — Exit Multiple",
        "End-of-horizon enterprise value from annual exit EBITDA.",
        {
            "terminal_ebitda": Input(concept="ebitda", kind="forecast"),
            "exit_ev_ebitda": Input("multiple", "instant", kind="assumption"),
        },
        "money",
        "terminal_ebitda*exit_ev_ebitda",
        "Positive final-year unadjusted EBITDA and trailing exit EV/EBITDA selected at valuation_date. No forward-year substitution.",
        positive=("terminal_ebitda", "exit_ev_ebitda"),
        period="custom",
        check=_terminal,
        variant="exit_ebitda",
        concept="terminal_value",
        repair=False,
    ),
    _present(
        95,
        "dcf_ev",
        "DCF Implied Enterprise Value",
        "Present operating value including continuing value.",
        {"terminal_value": Input(time="instant", kind="forecast", ownership="firm")},
        "sum(fcff[t]/(1+wacc)^t)+terminal_value/(1+wacc)^n",
        "Terminal value at last flow date covers subsequent flows only. Exclude non-operating assets.",
    ),
    Spec(
        96,
        "irr",
        "Internal Rate of Return",
        "Annual return that makes equity NPV zero.",
        {"initial_outlay": OUTLAY},
        "ratio",
        "solve(sum(flows[t]/(1+irr)^t)=initial_outlay)",
        "Positive initial outlay at valuation_date. Annual nonnegative net equity receipts with at least one inflow. No irregular dates or multiple sign changes.",
        positive=("initial_outlay",),
        period="custom",
        compute=_irr,
        numerical_root=True,
        check=_timeline,
        expand=_flows,
        variant="conventional_annual",
        complete=True,
        repair=False,
        mixed=True,
    ),
    Spec(
        97,
        "moic",
        "Multiple on Invested Capital",
        "Total investor value relative to paid-in capital.",
        {
            "distributions": POINT,
            "residual_equity_value": POINT,
            "invested_capital": POINT,
        },
        "multiple",
        "(distributions+residual_equity_value)/invested_capital",
        "Cumulative distributions and paid-in amounts as of valuation_date. Residual excludes distributed cash. No time weighting.",
        positive=("invested_capital",),
        nonnegative=("distributions", "residual_equity_value"),
        check=_asof,
        variant="total_value",
    ),
    Spec(
        98,
        "payback_period",
        "Payback Period",
        "Elapsed time until cumulative receipts cover the investment.",
        {"initial_outlay": OUTLAY},
        "years",
        "first_recovery_years(initial_outlay,flows)",
        "Positive initial outlay at valuation_date and annual nonnegative equity receipts. Uniform intra-year recovery. No discounting or extrapolation.",
        positive=("initial_outlay",),
        period="custom",
        compute=_payback,
        check=_timeline,
        expand=_flows,
        variant="linear_in_year",
        complete=True,
        repair=False,
        mixed=True,
    ),
]
