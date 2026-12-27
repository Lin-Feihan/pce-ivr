"""Period realization, full-acquisition pro formas and buyer value (77–87)."""

from ..facts import period
from .core import Input, Spec, require

PRE = Input(party="combined", tax="pre", kind="forecast")
POST = Input(party="combined", tax="post", kind="forecast")
RATE = Input("ratio", party="combined", kind="assumption")
BENEFIT = Input(party="combined", tax="post", ownership="firm", kind="forecast")
EPS = Input("per_share", party="combined", share=True, tax="post", kind="forecast")


def _year(f):
    require(
        f.period in ("FY", "CY") and (f.end - f.start).days in (364, 365),
        "FULL_YEAR_REQUIRED",
    )


def _combined(c, facts, values):
    _year(next(iter(facts.values())))
    require(c.result.kind == "forecast", "FORECAST_RESULT_REQUIRED")
    if c.result.role:
        require(c.result.role == "combined", "WRONG_RESULT_PARTY", True)
    if c.result.entity:
        require(
            all(
                f.entity == c.result.entity
                for f in facts.values()
                if f.role == "combined"
            ),
            "COMBINED_ENTITY_REVIEW",
        )
    if c.result.tax:
        expected = (
            "post"
            if c.formula
            in {
                "after_tax_synergies",
                "pro_forma_net_income",
                "pro_forma_eps",
                "eps_accretion_dilution",
            }
            else "pre"
        )
        require(c.result.tax == expected, "RESULT_TAX_MISMATCH", True)
    if c.formula == "eps_accretion_dilution":
        require(
            facts["pro_forma_eps"].share_class == facts["buyer_eps"].share_class,
            "SHARE_CLASS_MISMATCH",
            True,
        )
    for f in facts.values():
        if f.concept in ("revenue_synergies", "cost_synergies", "after_tax_synergies"):
            require(f.measure != "run_rate", "REALIZED_SYNERGIES_REQUIRED", True)
    require(c.result.measure != "run_rate", "RUN_RATE_RESULT_MISMATCH", True)


def _realization(number, label, base):
    return Spec(
        number,
        label.lower() + "_synergies",
        label + " Synergies",
        f"Projected annual {label.lower()} benefit after ramp-up.",
        {base: PRE, "realization_fraction": RATE},
        "money",
        base + "*realization_fraction",
        "Nonnegative annual run rate times the in-year capture fraction. "
        "Exclude one-time costs and items already in standalone forecasts.",
        variant="annual_realized",
        check=_combined,
        nonnegative=(base,),
        fractions=("realization_fraction",),
    )


def _cash_flows(c):
    require(
        set(c.schedules) == {"benefits", "reinvestment"}, "SYNERGY_SCHEDULE_REQUIRED"
    )
    benefits, reinvestment = c.schedules["benefits"], c.schedules["reinvestment"]
    require(
        0 < len(benefits) == len(reinvestment) <= 64, "MATCHED_ANNUAL_FLOWS_REQUIRED"
    )
    return {
        **dict.fromkeys(
            benefits,
            Input(
                concept="after_tax_synergies",
                party="combined",
                tax="post",
                ownership="firm",
                kind="forecast",
            ),
        ),
        **dict.fromkeys(
            reinvestment,
            Input(
                concept="synergy_net_reinvestment",
                party="combined",
                ownership="firm",
                kind="forecast",
            ),
        ),
    }


def _pv_expression(c):
    # Backward recursion discounts each pair once for each year to realization.
    _cash_flows(c)
    tail = ""
    for b, r in reversed(
        list(zip(c.schedules["benefits"], c.schedules["reinvestment"]))
    ):
        tail = f"({b}-{r}{'+' + tail if tail else ''})/(1+wacc)"
    return tail


def _pv_dates(c, facts, values):
    require(c.valuation_date, "VALUATION_DATE_REQUIRED")
    end = c.valuation_date
    require(facts["wacc"].end == end, "RATE_DATE_MISMATCH", True)
    if c.result.period or c.result.end:
        require(
            c.result.period == "instant" and c.result.end == end,
            "PV_DATE_MISMATCH",
            True,
        )
    if c.result.tax:
        require(c.result.tax == "post", "RESULT_TAX_MISMATCH", True)
    if c.result.ownership:
        require(c.result.ownership == "firm", "RESULT_OWNERSHIP_MISMATCH", True)
    for b, r in zip(c.schedules["benefits"], c.schedules["reinvestment"], strict=True):
        benefit = facts[b]
        _year(benefit)
        require(benefit.measure != "run_rate", "REALIZED_SYNERGIES_REQUIRED", True)
        require(
            period(benefit) == period(facts[r]) and (benefit.start - end).days == 1,
            "SYNERGY_TIMING_MISMATCH",
            True,
        )
        end = benefit.end


def _rate(values):
    require(values["wacc"] > -1, "INVALID_DISCOUNT_RATE", True)


def _costs(c):
    require(
        set(c.schedules) == {"costs"} and c.schedules["costs"],
        "INTEGRATION_SCHEDULE_REQUIRED",
    )
    return dict.fromkeys(
        c.schedules["costs"],
        Input(concept="integration_cost", party="combined", kind="forecast", tax="pre"),
    )


def _outlays(values):
    require(all(v >= 0 for v in values.values()), "UNSIGNED_COST_REQUIRED", True)


def _standalone(concept, tax):
    return {
        party + "_" + concept: Input(
            concept=concept, party=party, tax=tax, kind="forecast"
        )
        for party in ("buyer", "target")
    }


def _deal_date(c, facts, values):
    require(c.valuation_date, "VALUATION_DATE_REQUIRED")
    require(
        all(f.end == c.valuation_date for f in facts.values()),
        "DEAL_DATE_MISMATCH",
        True,
    )


SPECS = [
    _realization(77, "Revenue", "revenue_run_rate"),
    _realization(78, "Cost", "cost_savings_run_rate"),
    Spec(
        79,
        "after_tax_synergies",
        "After-Tax Synergies",
        "Incremental operating income after tax, before integration expenses.",
        {
            "revenue_synergies": PRE,
            "incremental_ebit_margin": RATE,
            "cost_synergies": PRE,
            "tax_rate": RATE,
        },
        "money",
        "(revenue_synergies*incremental_ebit_margin+cost_synergies)*(1-tax_rate)",
        "Full year. Use EBIT contribution on incremental sales and separate savings. "
        "One tax rate with full tax capacity. No change in standalone depreciation from savings.",
        fractions=("tax_rate",),
        nonnegative=("revenue_synergies", "cost_synergies"),
        check=_combined,
        variant="operating_profit",
    ),
    Spec(
        80,
        "pv_synergies",
        "Present Value of Synergies",
        "Present value of incremental unlevered cash flows before integration costs.",
        {
            "wacc": Input(
                "ratio",
                "instant",
                party="combined",
                ownership="firm",
                tax="post",
                kind="assumption",
            )
        },
        "money",
        "sum((benefits[t]-reinvestment[t])/(1+wacc)^t)",
        "Matched benefits and reinvestment schedules of 1–64 consecutive years from valuation_date. "
        "Subtract incremental capex less D&A plus operating NWC investment. "
        "Year-end cash flows, flat WACC above −100%, no residual value.",
        period="custom",
        variant="year_end_fcff",
        domain=_rate,
        expand=_cash_flows,
        expression=_pv_expression,
        check=_pv_dates,
        mixed=True,
        prices=True,
        complete=True,
        repair=False,
    ),
    Spec(
        81,
        "integration_costs",
        "Total Integration Costs",
        "Total expensed, one-time pre-tax integration charges in a forecast year.",
        {},
        "money",
        "sum(costs)",
        "Ordered costs schedule with distinct nonnegative charges. Exclude capitalized outlays and recurring costs.",
        check=_combined,
        expand=_costs,
        expression=lambda c: "+".join(_costs(c)),
        complete=True,
        domain=_outlays,
        variant="annual_expensed",
        repair=False,
    ),
    Spec(
        82,
        "pro_forma_revenue",
        "Pro Forma Revenue",
        "Combined annual sales after consolidation adjustments.",
        {
            **_standalone("revenue", "pre"),
            "revenue_synergies": PRE,
            "intercompany_sales": PRE,
            "purchase_revenue_adjustment": PRE,
        },
        "money",
        "buyer_revenue+target_revenue+revenue_synergies-intercompany_sales+purchase_revenue_adjustment",
        "Full acquisition for the year. Eliminate internal sales once and use a signed purchase accounting adjustment.",
        nonnegative=("intercompany_sales", "revenue_synergies"),
        check=_combined,
        variant="full_year",
        complete=True,
        repair=False,
    ),
    Spec(
        83,
        "pro_forma_ebitda",
        "Pro Forma EBITDA",
        "Combined annual EBITDA after one-time integration charges.",
        {
            **_standalone("ebitda", "pre"),
            "revenue_synergies": PRE,
            "incremental_ebitda_margin": RATE,
            "cost_synergies": PRE,
            "integration_costs": PRE,
            "purchase_ebitda_adjustment": PRE,
            "elimination_ebitda_adjustment": PRE,
        },
        "money",
        "buyer_ebitda+target_ebitda+revenue_synergies*incremental_ebitda_margin+cost_synergies-integration_costs+purchase_ebitda_adjustment+elimination_ebitda_adjustment",
        "Full acquisition. Apply incremental EBITDA margin only to new sales. "
        "Signed purchase and elimination effects exclude D&A. No normalization of integration charges.",
        check=_combined,
        nonnegative=("cost_synergies", "revenue_synergies", "integration_costs"),
        variant="full_year_unadjusted",
        complete=True,
        repair=False,
    ),
    Spec(
        84,
        "pro_forma_net_income",
        "Pro Forma Net Income",
        "Combined annual earnings attributable to common shareholders.",
        {
            **_standalone("common_net_income", "post"),
            "after_tax_synergies": BENEFIT,
            "integration_costs": PRE,
            "incremental_interest_expense": PRE,
            "tax_rate": RATE,
            "purchase_income_adjustment": POST,
            "other_financing_adjustment": POST,
            "elimination_income_adjustment": POST,
        },
        "money",
        "buyer_common_net_income+target_common_net_income+after_tax_synergies-(integration_costs+incremental_interest_expense)*(1-tax_rate)+purchase_income_adjustment+other_financing_adjustment+elimination_income_adjustment",
        "Full acquisition. Tax-effect deductible costs and new interest once. Signed after-tax adjustments "
        "include purchase D&A, other financing effects such as avoided target interest, and eliminations.",
        check=_combined,
        fractions=("tax_rate",),
        nonnegative=("integration_costs",),
        variant="full_year_common",
        complete=True,
        repair=False,
    ),
    Spec(
        85,
        "pro_forma_eps",
        "Pro Forma EPS",
        "Annual diluted common earnings per weighted-average combined share.",
        {
            "pro_forma_net_income": POST,
            "dilution_income_adjustment": POST,
            "pro_forma_diluted_shares": Input(
                "count", party="combined", share=True, kind="forecast"
            ),
        },
        "per_share",
        "(pro_forma_net_income+dilution_income_adjustment)/pro_forma_diluted_shares",
        "One class. Include issuance and dilutive instruments in the weighted count. "
        "Use a matched signed after-tax numerator adjustment. Dilution eligibility requires review.",
        check=_combined,
        positive=("pro_forma_diluted_shares",),
        variant="annual_diluted",
    ),
    Spec(
        86,
        "eps_accretion_dilution",
        "EPS Accretion/Dilution",
        "Relative change in annual buyer diluted EPS after the deal.",
        {
            "pro_forma_eps": EPS,
            "buyer_eps": Input(
                "per_share",
                concept="diluted_eps",
                party="buyer",
                share=True,
                tax="post",
                kind="forecast",
            ),
        },
        "ratio",
        "(pro_forma_eps-buyer_eps)/buyer_eps",
        "Same share class and positive standalone buyer EPS. No exchange-rate conversion.",
        check=_combined,
        positive=("buyer_eps",),
        variant="annual_diluted",
    ),
    Spec(
        87,
        "acquisition_net_value",
        "Acquisition Net Value Creation",
        "Buyer surplus after the premium to standalone enterprise value and deal costs.",
        {
            "standalone_ev": Input(
                time="instant",
                concept="enterprise_value",
                party="target",
                ownership="firm",
            ),
            "transaction_ev": Input(time="instant", party="target", ownership="firm"),
            "pv_synergies": Input(
                time="instant", party="combined", ownership="firm", tax="post"
            ),
            "pv_integration_costs": Input(time="instant", party="combined", tax="post"),
            "pv_transaction_costs": Input(time="instant", party="buyer", tax="post"),
        },
        "money",
        "standalone_ev+pv_synergies-transaction_ev-pv_integration_costs-pv_transaction_costs",
        "Full acquisition at valuation_date. Match EV bridges and price basis. "
        "After-tax costs must be absent from both synergy PV and transaction EV.",
        check=_deal_date,
        nonnegative=("pv_integration_costs", "pv_transaction_costs"),
        prices=True,
        mixed=True,
        variant="buyer_surplus",
        complete=True,
        repair=False,
    ),
]
