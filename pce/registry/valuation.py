"""Whole-company valuation. Source amounts are never inferred from missing items."""

import keyword
import re

from .consistency import measurement
from .core import Input, Spec, require

POINT = Input(time="instant")
PRICE = Input("per_share", "instant", share=True)
SHARES = Input("count", "instant", share=True)


def _as_of(c, facts, values, *, measured=False):
    if c.result.period and not measured:
        require(c.result.period == "instant", "VALUATION_RESULT_DATE_REQUIRED", True)
    for role, f in facts.items():
        if f.period == "instant" and c.valuation_date:
            require(f.end == c.valuation_date, "VALUATION_DATE_MISMATCH", True)
        if f.period == "instant" and c.result.end and not measured:
            require(f.end == c.result.end, "RESULT_DATE_MISMATCH", True)
        if role == "share_price":
            require(f.kind == "historical", "CURRENT_QUOTE_REQUIRED")
        if role in ("equity_value", "common_net_income", "common_book_equity", "fcfe"):
            require(f.ownership != "firm", "EQUITY_BASIS_REQUIRED", True)
        if role in ("enterprise_value", "ebit", "ebitda"):
            require(f.ownership != "equity", "FIRM_BASIS_REQUIRED", True)
        if role in ("ebit", "ebitda"):
            require(f.tax != "post", "PRE_TAX_EARNINGS_REQUIRED", True)
            require(f.measure != "adjusted", "REPORTED_EARNINGS_REQUIRED", True)
        if role in ("common_net_income", "fcfe"):
            require(f.tax != "pre", "POST_TAX_REQUIRED", True)


def _annual(c, facts, values):
    _as_of(c, facts, values, measured=True)
    point = next((f for f in facts.values() if f.period == "instant"), None)
    flow = next((f for f in facts.values() if f.period != "instant"), None)
    require(
        point and flow and flow.start and flow.end and point.end, "EV_FLOW_MISMATCH"
    )
    measurement(c, point, flow)
    require(point.kind != "forecast", "CURRENT_VALUATION_REQUIRED")
    require(flow.period in ("FY", "CY", "TTM", "LTM"), "ANNUAL_FLOW_REQUIRED")
    require(
        364 <= (flow.end - flow.start).days + 1 <= 371, "STUB_PERIOD_POLICY_REQUIRED"
    )
    if flow.kind == "forecast":
        require(c.valuation_date, "VALUATION_DATE_POLICY_REQUIRED")
        require(flow.period in ("FY", "CY"), "FORWARD_YEAR_REQUIRED")
        require(flow.start > point.end, "FORWARD_PERIOD_MISMATCH", True)
    else:
        require(flow.kind == "historical", "EARNINGS_BASIS_REQUIRED")
        require(point.end == flow.end, "VALUATION_DATE_POLICY_REQUIRED")


# Aliases in one group represent the same economic component. A reviewed
# bespoke adjustment may still be supplied by its own canonical concept.
DEBT = {"debt", "total_debt", "interest_bearing_debt", "total_interest_bearing_debt"}
CASH = {"cash", "cash_and_equivalents", "cash_and_cash_equivalents", "excess_cash"}
PREFERRED = {"preferred", "preferred_equity", "preferred_stock"}
NCI = {
    "nci",
    "non_controlling_interests",
    "non_controlling_interest",
    "noncontrolling_interests",
    "noncontrolling_interest",
    "minority_interest",
}
DEBT_PARTS = {"short_term_debt", "long_term_debt", "current_debt", "noncurrent_debt"}


def _components(c):
    adj = c.adjustments
    require(adj and c.adjustments_complete, "COMPLETE_SIGNED_BRIDGE_REQUIRED")
    direction = 1 if c.formula == "to_ev" else -1
    require(
        not {"equity_value", "enterprise_value"} & adj.keys(), "CIRCULAR_BRIDGE", True
    )
    for group in (DEBT, CASH, PREFERRED, NCI):
        require(len(group & adj.keys()) <= 1, "DOUBLE_COUNT", True)
    if DEBT & adj.keys():
        require(not DEBT_PARTS & adj.keys(), "DOUBLE_COUNT", True)
    for group in (
        {"short_term_debt", "current_debt"},
        {"long_term_debt", "noncurrent_debt"},
    ):
        require(len(group & adj.keys()) <= 1, "OVERLAPPING_DEBT_REVIEW")
    if "net_debt" in adj:
        require(not (DEBT | DEBT_PARTS | CASH) & adj.keys(), "DOUBLE_COUNT", True)
    for name, sign in adj.items():
        require(
            re.fullmatch(r"[a-z][a-z0-9_]*", name) and not keyword.iskeyword(name),
            "INVALID_BRIDGE_ROLE",
        )
        if name in DEBT | DEBT_PARTS | PREFERRED | NCI | {
            "net_debt",
            "debt_like_items",
        }:
            require(sign == direction, "WRONG_BRIDGE_SIGN", True)
        if name in CASH | {"cash_like_items", "non_operating_assets"}:
            require(sign == -direction, "WRONG_BRIDGE_SIGN", True)
    return dict.fromkeys(sorted(adj), POINT)


def _bridge_formula(c):
    base = "equity_value" if c.formula == "to_ev" else "enterprise_value"
    return base + "".join(
        ("+" if c.adjustments[k] > 0 else "-") + k for k in _components(c)
    )


def _gross_balances(values):
    for name in (
        DEBT | DEBT_PARTS | CASH | {"debt_like_items", "cash_like_items"}
    ) & values.keys():
        require(values[name] >= 0, "UNSIGNED_GROSS_BALANCE_REQUIRED")


def _bridge(number, formula_id, label, base, output):
    return Spec(
        number,
        formula_id,
        label,
        "Reconcile common equity and operating asset values.",
        {base: POINT},
        "money",
        base + " + signed adjustments",
        "Complete same-date bridge. Add debt, preferred and NCI and subtract cash for EV. "
        "Reverse for equity. Net debt replaces debt and cash. Review bespoke items for overlap.",
        expand=_components,
        expression=_bridge_formula,
        complete=True,
        check=_as_of,
        domain=_gross_balances,
        concept=output,
        variant="signed_bridge",
    )


ANNUAL = (
    "Use a full year ending on the valuation date or a future FY/CY forecast "
    "with explicit valuation_date. No stubs or blended periods."
)


def _multiple(number, formula_id, name, numerator, denominator, meaning):
    return Spec(
        number,
        formula_id,
        name,
        meaning,
        {numerator: POINT, denominator: Input()},
        "multiple",
        f"{numerator}/{denominator}",
        ANNUAL,
        period="custom",
        positive=(denominator,),
        mixed=True,
        check=_annual,
        variant="aggregate_annual",
    )


def _implied(number, formula_id, name, multiple, metric, output):
    return Spec(
        number,
        formula_id,
        name,
        f"Apply a selected {multiple} multiple to the subject's earnings.",
        {multiple: Input("multiple", "instant"), metric: Input()},
        "money",
        f"{multiple}*{metric}",
        ANNUAL + " Peer selection and matching multiple basis require review.",
        period="custom",
        positive=(multiple, metric),
        mixed=True,
        check=_annual,
        concept=output,
        variant="selected_annual_multiple",
    )


SPECS = [
    Spec(
        41,
        "market_cap",
        "Equity value / market capitalization",
        "Market value of outstanding common shares.",
        {"share_price": PRICE, "basic_shares": SHARES},
        "money",
        "share_price*basic_shares",
        "One common class at one date. Exclude treasury shares and potential dilution.",
        positive=("basic_shares",),
        nonnegative=("share_price",),
        check=_as_of,
        variant="basic",
        concept="equity_value",
    ),
    _bridge(
        42,
        "to_ev",
        "Equity value to enterprise value",
        "equity_value",
        "enterprise_value",
    ),
    _bridge(
        43,
        "to_equity",
        "Enterprise value to equity value",
        "enterprise_value",
        "equity_value",
    ),
    _multiple(
        44,
        "price_earnings",
        "Price to earnings (P/E)",
        "equity_value",
        "common_net_income",
        "Common equity value per unit of earnings attributable to common shareholders.",
    ),
    Spec(
        45,
        "price_book",
        "Price to book (P/B)",
        "Market value per unit of common book equity.",
        {"equity_value": POINT, "common_book_equity": POINT},
        "multiple",
        "equity_value/common_book_equity",
        "Same-date positive common book value, excluding preferred and NCI.",
        positive=("common_book_equity",),
        check=_as_of,
        variant="aggregate",
    ),
    _multiple(
        46,
        "price_sales",
        "Price to sales (P/S)",
        "equity_value",
        "revenue",
        "Common equity value relative to consolidated sales. Sensitive to capital structure.",
    ),
    _multiple(
        47,
        "ev_revenue",
        "EV / Revenue",
        "enterprise_value",
        "revenue",
        "Enterprise value per unit of consolidated revenue.",
    ),
    _multiple(
        48,
        "ev_ebitda",
        "EV / EBITDA",
        "enterprise_value",
        "ebitda",
        "Enterprise value per unit of unadjusted EBITDA.",
    ),
    _multiple(
        49,
        "ev_ebit",
        "EV / EBIT",
        "enterprise_value",
        "ebit",
        "Enterprise value per unit of unadjusted EBIT.",
    ),
    Spec(
        50,
        "fcf_yield",
        "Free cash flow yield",
        "Cash flow available to equity relative to common equity value.",
        {"fcfe": Input(), "equity_value": POINT},
        "ratio",
        "fcfe/equity_value",
        ANNUAL + " Negative FCFE is meaningful. Exclude FCFF.",
        period="custom",
        positive=("equity_value",),
        mixed=True,
        check=_annual,
        variant="fcfe",
    ),
    _implied(
        51,
        "implied_ev",
        "Implied enterprise value from multiples",
        "ev_ebitda",
        "ebitda",
        "enterprise_value",
    ),
    _implied(
        52,
        "implied_equity",
        "Implied equity value from multiples",
        "price_earnings",
        "common_net_income",
        "equity_value",
    ),
    Spec(
        53,
        "implied_share_price",
        "Implied share price",
        "Diluted common equity value per diluted share.",
        {
            "equity_value": Input("money", "instant", share=True),
            "fully_diluted_shares": SHARES,
        },
        "per_share",
        "equity_value/fully_diluted_shares",
        "Require a matched diluted numerator and share count at the same date. No option pricing.",
        positive=("fully_diluted_shares",),
        nonnegative=("equity_value",),
        check=_as_of,
        variant="fully_diluted",
        mixed=True,
    ),
    Spec(
        54,
        "implied_upside",
        "Implied upside / downside",
        "Signed implied price return excluding dividends.",
        {"implied_share_price": PRICE, "share_price": PRICE},
        "ratio",
        "(implied_share_price-share_price)/share_price",
        "Same valuation date and share class. No delay or total return adjustment.",
        positive=("share_price",),
        nonnegative=("implied_share_price",),
        check=_as_of,
        variant="price_return",
        mixed=True,
    ),
]
