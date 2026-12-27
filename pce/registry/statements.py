"""Profitability, growth, liquidity, leverage and operating cash flow (01–40)."""

import keyword
import re
from decimal import Decimal, localcontext
from fractions import Fraction

from ..facts import period
from .core import Input, Spec, require

FLOW = Input()
STOCK = Input(time="instant")


def _pair(start, end, years):
    return (start.year + years, start.month, start.day) == (
        end.year,
        end.month,
        end.day,
    )


def _annual(f):
    # Accept calendar anniversaries, including leap years. Week-based years
    # need an explicit comparability policy.
    return f.period in {"FY", "CY", "LTM", "TTM"} and (f.end - f.start).days in (
        364,
        365,
    )


def _bracket(c, facts, values):
    opening, closing = facts["opening"], facts["closing"]
    flow = next(
        f for key, f in facts.items() if key not in ("opening", "closing", "days")
    )
    require(
        (flow.start - opening.end).days == 1 and closing.end == flow.end,
        "BALANCE_DATES_MISMATCH",
        True,
    )
    if "days" in values:
        require(
            period(facts["days"]) == period(flow)
            and values["days"] == (flow.end - flow.start).days + 1,
            "DAY_COUNT_MISMATCH",
            True,
        )
    if c.result.period:
        require(period(c.result) == period(flow), "OUTPUT_PERIOD_MISMATCH", True)


def _balances(concept):
    return {
        key: Input(time="instant", concept=concept) for key in ("opening", "closing")
    }


def _average(values):
    require(values["opening"] + values["closing"] > 0, "NONPOSITIVE_AVERAGE_BASE")


def _return(n, key, label, income, capital):
    return Spec(
        n,
        key,
        label,
        f"Period {income} earned per unit of average {capital}.",
        {income: FLOW, **_balances(capital)},
        "ratio",
        f"{income}/((opening+closing)/2)",
        "Simple positive average of prior close and period end. No annualization.",
        period="custom",
        variant="average_balance",
        check=_bracket,
        domain=_average,
    )


def _adjustments(c):
    require(c.adjustments, "ADJUSTMENT_SCHEDULE_REQUIRED")
    require(
        all(
            re.fullmatch("[a-z][a-z0-9_]*", role) and not keyword.iskeyword(role)
            for role in c.adjustments
        ),
        "INVALID_ADJUSTMENT_ROLE",
    )
    require(
        not {
            "ebit",
            "net_income",
            "interest_expense",
            "net_interest_expense",
            "income_tax_expense",
            "depreciation_amortization",
            "adjusted_ebitda",
        }
        & c.adjustments.keys(),
        "DOUBLE_COUNT",
        True,
    )
    return {key: FLOW for key in sorted(c.adjustments)}


def _signed(c):
    return "ebitda" + "".join(
        ("+" if c.adjustments[k] == 1 else "-") + k for k in _adjustments(c)
    )


def _magnitudes(values):
    require(
        all(v >= 0 for k, v in values.items() if k != "ebitda"),
        "ADJUSTMENT_MAGNITUDE_REQUIRED",
    )


def _growth_dates(c, facts, values):
    current = next(f for key, f in facts.items() if key.startswith("current_"))
    prior = next(f for key, f in facts.items() if key.startswith("prior_"))
    require(
        current.period == prior.period and current.start > prior.end,
        "GROWTH_PERIOD_MISMATCH",
        True,
    )
    yoy = _pair(prior.start, current.start, 1) and _pair(prior.end, current.end, 1)
    adjacent = (current.start - prior.end).days == 1 and (
        current.end - current.start == prior.end - prior.start
        or (
            current.period == "Q"
            and all(89 <= (f.end - f.start).days + 1 <= 92 for f in facts.values())
        )
    )
    require(yoy or adjacent, "DURATION_POLICY_REQUIRED")
    if c.result.period:
        require(period(c.result) == period(current), "OUTPUT_PERIOD_MISMATCH", True)


def _growth(n, key, name, concept):
    a, b = "current_" + concept, "prior_" + concept
    eps = concept == "eps"
    role = Input(
        "per_share" if eps else "money",
        concept="diluted_eps" if eps else concept,
        share=eps,
    )
    return Spec(
        n,
        key,
        name + " Growth",
        f"Relative change in {name.lower()} from a positive base.",
        {a: role, b: role},
        "ratio",
        f"({a}-{b})/{b}",
        "Aligned year-on-year or consecutive comparable durations."
        + (" Diluted EPS only." if eps else ""),
        period="custom",
        positive=(b,),
        check=_growth_dates,
    )


def _years(c, facts, values):
    a, b, duration = facts["start_revenue"], facts["end_revenue"], facts["years"]
    n = values["years"]
    if c.result.period:
        require(period(c.result) == period(duration), "OUTPUT_PERIOD_MISMATCH", True)
    require(
        _annual(a)
        and _annual(b)
        and a.period == b.period
        and duration.period == "interval",
        "ANNUAL_REVENUE_REQUIRED",
    )
    require(
        _pair(a.end, b.end, n)
        and _pair(a.start, b.start, n)
        and duration.start == a.end
        and duration.end == b.end,
        "CAGR_INTERVAL_MISMATCH",
        True,
    )


def _compound(values):
    n = values["years"]
    require(n.denominator == 1 and 1 <= n <= 9998, "INTEGER_YEAR_SPAN_REQUIRED")
    ratio = values["end_revenue"] / values["start_revenue"]
    if n == 1:
        return ratio - 1
    with localcontext() as ctx:
        ctx.prec = 120
        q = Decimal(ratio.numerator) / Decimal(ratio.denominator)
        estimate = Fraction(q ** (Decimal(1) / int(n)) - 1)
        simple = estimate.limit_denominator(10**30)
        if n <= 512 and (1 + simple) ** int(n) == ratio:
            return simple
        return estimate


def _ltm(c, facts, values):
    year, current, prior = facts["full_year"], facts["current_ytd"], facts["prior_ytd"]
    require(
        _annual(year)
        and year.period in {"FY", "CY"}
        and current.period == prior.period == "YTD",
        "LTM_PERIOD_TYPES",
        True,
    )
    require(
        prior.start == year.start
        and prior.end < year.end
        and (current.start - year.end).days == 1
        and _pair(prior.end, current.end, 1),
        "LTM_OVERLAP_MISMATCH",
        True,
    )
    if c.result.period:
        require(
            c.result.period in {"LTM", "TTM"}
            and c.result.start
            and (c.result.start - prior.end).days == 1
            and c.result.end == current.end,
            "OUTPUT_PERIOD_MISMATCH",
            True,
        )


def _leverage(c, facts, values):
    require(_annual(facts["ebitda"]), "ANNUAL_EBITDA_REQUIRED")


def _service(values):
    require(
        values["cash_interest"] + values["scheduled_principal"] > 0, "NO_DEBT_SERVICE"
    )


def _change(c, facts, values):
    first, last = facts["opening"].end, facts["closing"].end
    require(first < last, "REVERSED_BALANCE_DATES", True)
    if c.result.period:
        require(
            c.result.start
            and c.result.period != "instant"
            and (c.result.start - first).days == 1
            and c.result.end == last,
            "OUTPUT_PERIOD_MISMATCH",
            True,
        )


def _days(n, key, label, balance, flow):
    return Spec(
        n,
        key,
        label,
        f"Average {balance} expressed in days of {flow}.",
        {**_balances(balance), flow: FLOW, "days": Input("days")},
        "days",
        f"((opening+closing)/2)*days/{flow}",
        "Two-point average. Use actual inclusive period days and a positive flow.",
        period="custom",
        check=_bracket,
        positive=(flow, "days"),
        nonnegative=("opening", "closing"),
        variant="actual_days",
    )


SPECS = [
    Spec(
        1,
        "gross_margin",
        "Gross Margin",
        "Gross profit per unit of revenue.",
        {"gross_profit": FLOW, "revenue": FLOW},
        "ratio",
        "gross_profit/revenue",
        "Reported gross profit and positive revenue.",
        positive=("revenue",),
    ),
    Spec(
        2,
        "operating_margin",
        "Operating Margin",
        "Operating income per unit of revenue.",
        {"operating_income": FLOW, "revenue": FLOW},
        "ratio",
        "operating_income/revenue",
        "Reported operating income and positive revenue.",
        positive=("revenue",),
    ),
    Spec(
        3,
        "ebitda_margin",
        "EBITDA Margin",
        "Unadjusted EBITDA per unit of revenue.",
        {"ebitda": FLOW, "revenue": FLOW},
        "ratio",
        "ebitda/revenue",
        "Positive revenue. Excludes adjusted EBITDA.",
        positive=("revenue",),
    ),
    Spec(
        4,
        "net_margin",
        "Net Profit Margin",
        "Net income per unit of revenue.",
        {"net_income": FLOW, "revenue": FLOW},
        "ratio",
        "net_income/revenue",
        "Same reporting perimeter and positive revenue.",
        positive=("revenue",),
    ),
    _return(5, "roa", "Return on Assets", "net_income", "total_assets"),
    _return(6, "roe", "Return on Equity", "common_net_income", "common_equity"),
    _return(7, "roic", "Return on Invested Capital", "nopat", "invested_capital"),
    Spec(
        8,
        "ebit",
        "EBIT",
        "Earnings before interest and income taxes.",
        {"net_income": FLOW, "net_interest_expense": FLOW, "income_tax_expense": FLOW},
        "money",
        "net_income+net_interest_expense+income_tax_expense",
        "Consolidated net income. Expenses positive, benefits and net interest income negative.",
    ),
    Spec(
        9,
        "ebitda",
        "EBITDA",
        "EBIT before depreciation and amortization.",
        {"ebit": FLOW, "depreciation_amortization": FLOW},
        "money",
        "ebit+depreciation_amortization",
        "Only add back nonnegative charges already deducted in EBIT.",
        nonnegative=("depreciation_amortization",),
    ),
    Spec(
        10,
        "adjusted_ebitda",
        "Adjusted EBITDA",
        "EBITDA normalized by reviewed inclusions and exclusions.",
        {"ebitda": FLOW},
        "money",
        "ebitda ± adjustments",
        "Signed policy applied to nonnegative amounts in sorted role order. Reviewer establishes eligibility.",
        expand=_adjustments,
        expression=_signed,
        domain=_magnitudes,
        complete=True,
        repair=False,
    ),
    _growth(11, "growth", "Revenue", "revenue"),
    _growth(12, "gross_profit_growth", "Gross Profit", "gross_profit"),
    _growth(13, "ebitda_growth", "EBITDA", "ebitda"),
    _growth(14, "net_income_growth", "Net Income", "net_income"),
    _growth(15, "eps_growth", "EPS", "eps"),
    Spec(
        16,
        "cagr",
        "Compound Annual Growth Rate",
        "Annualized compound change in annual revenue.",
        {
            "start_revenue": Input(concept="revenue"),
            "end_revenue": Input(concept="revenue"),
            "years": Input("years"),
        },
        "ratio",
        "(end_revenue/start_revenue)^(1/years)-1",
        "Positive revenue. Whole calendar years measured between closing dates.",
        variant="revenue",
        period="custom",
        positive=("start_revenue", "end_revenue", "years"),
        check=_years,
        compute=_compound,
        numerical_root=True,
        repair=False,
    ),
    Spec(
        17,
        "ltm",
        "Last Twelve Months",
        "Trailing revenue after replacing last year's comparable stub.",
        {
            role: Input(concept="revenue")
            for role in ("full_year", "current_ytd", "prior_ytd")
        },
        "money",
        "full_year+current_ytd-prior_ytd",
        "Full fiscal or calendar year and matching YTD cutoffs. No week-based stubs.",
        period="custom",
        check=_ltm,
        variant="revenue",
        concept="revenue",
    ),
    Spec(
        18,
        "margin_change",
        "Margin Change",
        "Absolute change in operating margin.",
        {
            role: Input("ratio", concept="operating_margin")
            for role in ("current_margin", "prior_margin")
        },
        "delta",
        "current_margin-prior_margin",
        "Aligned year-on-year or consecutive comparable periods. Report in pp or bps.",
        period="custom",
        check=_growth_dates,
        variant="operating_margin",
    ),
    Spec(
        19,
        "current_ratio",
        "Current Ratio",
        "Current assets per unit of current liabilities.",
        {"current_assets": STOCK, "current_liabilities": STOCK},
        "multiple",
        "current_assets/current_liabilities",
        "Positive current liabilities.",
        positive=("current_liabilities",),
        nonnegative=("current_assets",),
    ),
    Spec(
        20,
        "quick_ratio",
        "Quick Ratio",
        "Near-liquid assets available per unit of current liabilities.",
        {
            k: STOCK
            for k in (
                "cash",
                "marketable_securities",
                "net_receivables",
                "current_liabilities",
            )
        },
        "multiple",
        "(cash+marketable_securities+net_receivables)/current_liabilities",
        "Unrestricted cash including equivalents. Exclude overlaps, inventory and prepayments.",
        positive=("current_liabilities",),
        nonnegative=("cash", "marketable_securities", "net_receivables"),
    ),
    Spec(
        21,
        "cash_ratio",
        "Cash Ratio",
        "Immediate cash coverage of current liabilities.",
        {"cash": STOCK, "current_liabilities": STOCK},
        "multiple",
        "cash/current_liabilities",
        "Unrestricted cash and equivalents only. Positive current liabilities.",
        positive=("current_liabilities",),
        nonnegative=("cash",),
    ),
    Spec(
        22,
        "liabilities_to_assets",
        "Total Liabilities to Total Assets",
        "Liabilities as a fraction of assets.",
        {"total_liabilities": STOCK, "total_assets": STOCK},
        "ratio",
        "total_liabilities/total_assets",
        "Positive assets. May exceed 100% with negative equity.",
        positive=("total_assets",),
        nonnegative=("total_liabilities",),
    ),
    Spec(
        23,
        "debt_to_equity",
        "Debt to Equity",
        "Interest-bearing debt per unit of book equity.",
        {"total_debt": STOCK, "book_equity": STOCK},
        "multiple",
        "total_debt/book_equity",
        "Positive book equity only. Excludes operating liabilities.",
        positive=("book_equity",),
        nonnegative=("total_debt",),
    ),
    Spec(
        24,
        "total_debt",
        "Total Interest-Bearing Debt",
        "Gross current and noncurrent borrowings.",
        {"current_debt": STOCK, "noncurrent_debt": STOCK},
        "money",
        "current_debt+noncurrent_debt",
        "Current maturities only in current debt. Apply one reviewed lease perimeter.",
        nonnegative=("current_debt", "noncurrent_debt"),
    ),
    Spec(
        25,
        "net_debt",
        "Net Debt",
        "Gross borrowings less available cash.",
        {"total_debt": STOCK, "cash": STOCK},
        "money",
        "total_debt-cash",
        "Unrestricted cash and equivalents. Negative results denote net cash.",
        nonnegative=("total_debt", "cash"),
    ),
    Spec(
        26,
        "debt_to_ebitda",
        "Total Debt to EBITDA",
        "Gross leverage at period close.",
        {"total_debt": STOCK, "ebitda": FLOW},
        "multiple",
        "total_debt/ebitda",
        "Positive unadjusted annual or trailing EBITDA.",
        period="end",
        check=_leverage,
        positive=("ebitda",),
        nonnegative=("total_debt",),
    ),
    Spec(
        27,
        "net_debt_to_ebitda",
        "Net Debt to EBITDA",
        "Net leverage at period close.",
        {"net_debt": STOCK, "ebitda": FLOW},
        "multiple",
        "net_debt/ebitda",
        "Positive unadjusted annual or trailing EBITDA. Net cash allowed.",
        period="end",
        check=_leverage,
        positive=("ebitda",),
    ),
    Spec(
        28,
        "interest_coverage",
        "Interest Coverage Ratio",
        "EBIT coverage of gross interest expense.",
        {"ebit": FLOW, "interest_expense": FLOW},
        "multiple",
        "ebit/interest_expense",
        "Expense is a positive magnitude. Losses may give negative coverage.",
        positive=("interest_expense",),
    ),
    Spec(
        29,
        "dscr",
        "Debt Service Coverage Ratio",
        "Cash available to cover scheduled debt service.",
        {"cfads": FLOW, "cash_interest": FLOW, "scheduled_principal": FLOW},
        "multiple",
        "cfads/(cash_interest+scheduled_principal)",
        "Use pre-service CFADS and nonnegative contractual obligations with a positive sum.",
        nonnegative=("cash_interest", "scheduled_principal"),
        domain=_service,
    ),
    Spec(
        30,
        "nwc",
        "Net Working Capital",
        "Current resources less current obligations.",
        {"current_assets": STOCK, "current_liabilities": STOCK},
        "money",
        "current_assets-current_liabilities",
        "Balance sheet definition including current financing. Negative NWC allowed.",
        nonnegative=("current_assets", "current_liabilities"),
    ),
    Spec(
        31,
        "fcf",
        "Free Cash Flow",
        "Operating cash flow remaining after capital expenditures.",
        {"cfo": FLOW, "capex": FLOW},
        "money",
        "cfo-capex",
        "Reported CFO and nonnegative capex outlay.",
        nonnegative=("capex",),
    ),
    Spec(
        32,
        "fcff",
        "Free Cash Flow to Firm",
        "Unlevered cash flow after operating reinvestment.",
        {
            k: FLOW
            for k in (
                "nopat",
                "depreciation_amortization",
                "capex",
                "change_in_operating_nwc",
            )
        },
        "money",
        "nopat+depreciation_amortization-capex-change_in_operating_nwc",
        "Only D&A as noncash charge. Positive capex outlay and operating NWC increases consume cash.",
        wrong=("nopat+depreciation_amortization-capex+change_in_operating_nwc",),
        nonnegative=("capex", "depreciation_amortization"),
    ),
    Spec(
        33,
        "fcfe",
        "Free Cash Flow to Equity",
        "Levered cash after reinvestment and net borrowing.",
        {"cfo": FLOW, "capex": FLOW, "net_borrowing": FLOW},
        "money",
        "cfo-capex+net_borrowing",
        "CFO after cash interest. Positive capex outlay. Borrowings less repayments.",
        wrong=("cfo-capex-net_borrowing",),
        nonnegative=("capex",),
    ),
    Spec(
        34,
        "cash_conversion_ratio",
        "Cash Conversion Ratio",
        "Operating cash flow per unit of net income.",
        {"cfo": FLOW, "net_income": FLOW},
        "multiple",
        "cfo/net_income",
        "Positive net income only. Excludes FCF-based definitions.",
        positive=("net_income",),
    ),
    Spec(
        35,
        "capex_to_revenue",
        "Capital Expenditure to Revenue",
        "Capital spending as a share of revenue.",
        {"capex": FLOW, "revenue": FLOW},
        "ratio",
        "capex/revenue",
        "Nonnegative gross outlay and positive revenue.",
        positive=("revenue",),
        nonnegative=("capex",),
    ),
    _days(36, "dso", "Days Sales Outstanding", "net_receivables", "credit_sales"),
    _days(37, "dio", "Days Inventory Outstanding", "inventory", "cost_of_goods_sold"),
    _days(38, "dpo", "Days Payable Outstanding", "trade_payables", "credit_purchases"),
    Spec(
        39,
        "ccc",
        "Cash Conversion Cycle",
        "Inventory and collection time net of supplier credit.",
        {k: Input("days") for k in ("dso", "dio", "dpo")},
        "days",
        "dso+dio-dpo",
        "Use one day-count convention. Negative cycles allowed.",
        wrong=("dso+dio+dpo",),
        nonnegative=("dso", "dio", "dpo"),
    ),
    Spec(
        40,
        "change_in_nwc",
        "Change in Net Working Capital",
        "Closing NWC less opening NWC.",
        _balances("nwc"),
        "money",
        "closing-opening",
        "Balance sheet NWC increase is positive. Not an operating cash flow adjustment.",
        period="custom",
        check=_change,
    ),
]
