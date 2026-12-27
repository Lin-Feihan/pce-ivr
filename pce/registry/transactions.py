"""Transaction mechanics (55–67), purchase price and financing (68–76)."""

from ..facts import period
from .core import Input, Spec, require
from .statements import _annual

TARGET = Input(time="instant", party="target")
BUYER = Input(time="instant", party="buyer")
COMBINED = Input(time="instant", party="combined")
TARGET_PRICE = Input("per_share", "instant", party="target", share=True)
BUYER_PRICE = Input("per_share", "instant", party="buyer", share=True)
TARGET_COUNT = Input("count", "instant", party="target", share=True)
BUYER_COUNT = Input("count", "instant", party="buyer", share=True)


def _premium(c, facts, values):
    offer = facts["offer_price"]
    reference = facts.get("unaffected_price") or facts["vwap"]
    require(reference.end <= offer.end, "POST_OFFER_REFERENCE", True)
    if c.valuation_date:
        require(c.valuation_date == offer.end, "OFFER_DATE_MISMATCH", True)
    if c.result.end:
        require(
            c.result.period == "instant" and c.result.end == offer.end,
            "RESULT_DATE_MISMATCH",
            True,
        )
    if "vwap" in facts:
        require(c.baseline, "VWAP_CUTOFF_REQUIRED")
        require(c.baseline == reference.end, "WRONG_VWAP_CUTOFF", True)


def _vwap_roles(c):
    require(set(c.schedules) == {"prices", "volumes"}, "VWAP_SCHEDULE_REQUIRED")
    p, v = c.schedules["prices"], c.schedules["volumes"]
    require(p and len(p) == len(v), "PAIRED_VWAP_BUCKETS_REQUIRED")
    return {
        **dict.fromkeys(
            p, Input("per_share", "flow", "bucket_vwap", kind="historical", share=True)
        ),
        **dict.fromkeys(
            v, Input("count", "flow", "trade_volume", kind="historical", share=True)
        ),
    }


def _vwap_expr(c):
    p, v = c.schedules["prices"], c.schedules["volumes"]
    return (
        "("
        + "+".join(f"{x}*{y}" for x, y in zip(p, v, strict=True))
        + ")/("
        + "+".join(v)
        + ")"
    )


def _vwap_window(c, facts, values):
    prices, volumes = c.schedules["prices"], c.schedules["volumes"]
    last = None
    for p, v in zip(prices, volumes, strict=True):
        require(period(facts[p]) == period(facts[v]), "VWAP_BUCKET_MISMATCH", True)
        require(last is None or facts[p].start > last, "VWAP_OVERLAP_OR_ORDER", True)
        last = facts[p].end
        require(values[v] > 0, "POSITIVE_VOLUME_REQUIRED")
    if c.baseline:
        require(last == c.baseline, "WRONG_VWAP_CUTOFF", True)
    if c.result.end:
        require(
            c.result.start == facts[prices[0]].start and c.result.end == last,
            "VWAP_WINDOW_MISMATCH",
            True,
        )


def _magnitudes(values):
    require(all(x >= 0 for x in values.values()), "NEGATIVE_MAGNITUDE", True)


def _issued_class(c, facts, values):
    buyer = facts.get("buyer_share_price") or facts["exchange_ratio"]
    if c.result.role:
        require(c.result.role == "buyer", "WRONG_RESULT_PARTY", True)
    if c.result.entity:
        require(c.result.entity == buyer.entity, "ISSUER_ALIAS_REVIEW")
    if c.result.share_class:
        require(
            c.result.share_class == buyer.share_class, "ISSUED_CLASS_MISMATCH", True
        )


def _lines(c):
    group, role = {
        "fully_diluted_shares": ("incremental_shares", TARGET_COUNT),
        "total_sources": ("sources", COMBINED),
        "total_uses": ("uses", COMBINED),
    }[c.formula]
    require(set(c.schedules) == {group} and c.schedules[group], "LINE_ITEMS_REQUIRED")
    names = c.schedules[group]
    require(
        not {
            "fully_diluted_shares",
            "total_sources",
            "total_uses",
            "sources_uses_balance",
        }.intersection(names),
        "TOTAL_AS_COMPONENT",
        True,
    )
    return dict.fromkeys(names, role)


def _line_sum(c):
    base = ["basic_shares"] if c.formula == "fully_diluted_shares" else []
    return "+".join([*base, *_lines(c)])


def _stake(values):
    require(
        values["shares_acquired"] <= values["basic_shares"],
        "STAKE_EXCEEDS_100_PERCENT",
        True,
    )


def _balance(values):
    require(
        values["total_sources"] == values["total_uses"], "UNBALANCED_FINANCING", True
    )


def _interest(c, facts, values):
    rate = facts["annual_interest_rate"]
    require(_annual(rate), "ANNUAL_RATE_PERIOD_REQUIRED")
    require(
        (rate.start - facts["incremental_debt"].end).days == 1,
        "OPENING_DEBT_MISMATCH",
        True,
    )
    if c.result.end:
        require(period(c.result) == period(rate), "INTEREST_PERIOD_MISMATCH", True)
    require(c.result.tax != "post", "PRE_TAX_EXPENSE_REQUIRED", True)


def _leverage(c, facts, values):
    f = facts["pro_forma_ebitda"]
    require(_annual(f), "ANNUAL_EBITDA_REQUIRED")
    require(f.tax != "post" and f.ownership != "equity", "EBITDA_BASIS_MISMATCH", True)


SPECS = [
    Spec(
        55,
        "premium",
        "Acquisition premium",
        "Offer relative to the unaffected price.",
        {
            "offer_price": Input("per_share", "instant"),
            "unaffected_price": Input("per_share", "instant", kind="historical"),
        },
        "ratio",
        "(offer_price-unaffected_price)/unaffected_price",
        "Use a confirmed unaffected baseline date no later than the offer. Discounts are permitted.",
        period="custom",
        check=_premium,
        positive=("unaffected_price",),
        nonnegative=("offer_price",),
        variant="unaffected_price",
    ),
    Spec(
        56,
        "vwap",
        "Volume-weighted average price (VWAP)",
        "Aggregate trading value per share across disjoint trading intervals.",
        {},
        "per_share",
        "sum(bucket_vwap*trade_volume)/sum(trade_volume)",
        "Paired prices and volumes schedules by interval, with bucket_vwap and trade_volume concepts. "
        "Confirm coverage, positive volume and corporate action adjustments. No close-price proxy.",
        period="custom",
        expand=_vwap_roles,
        expression=_vwap_expr,
        domain=_magnitudes,
        check=_vwap_window,
        complete=True,
        variant="ordered_buckets",
    ),
    Spec(
        57,
        "premium_to_vwap",
        "Acquisition premium to VWAP",
        "Offer relative to target VWAP through the baseline date.",
        {
            "offer_price": TARGET_PRICE,
            "vwap": Input(
                "per_share", "flow", party="target", kind="historical", share=True
            ),
        },
        "ratio",
        "(offer_price-vwap)/vwap",
        "Match target class. Require baseline at the window end no later than the offer.",
        period="custom",
        check=_premium,
        positive=("vwap",),
        nonnegative=("offer_price",),
    ),
    Spec(
        58,
        "equity_purchase_price",
        "Equity purchase price",
        "Gross offer consideration for the acquired block.",
        {"offer_price": TARGET_PRICE, "shares_acquired": TARGET_COUNT},
        "money",
        "offer_price*shares_acquired",
        "Uniform offer and shares actually purchased. Partial purchases do not imply full equity value.",
        positive=("shares_acquired",),
        nonnegative=("offer_price",),
        variant="acquired_block",
    ),
    Spec(
        59,
        "transaction_ev",
        "Transaction enterprise value",
        "Enterprise value implied by a full-company offer.",
        {
            "offer_price": TARGET_PRICE,
            "fully_diluted_shares": TARGET_COUNT,
            "total_debt": TARGET,
            "debt_like_items": TARGET,
            "cash": TARGET,
            "cash_like_items": TARGET,
            "preferred_equity": TARGET,
            "nci": TARGET,
        },
        "money",
        "offer_price*fully_diluted_shares+total_debt+debt_like_items-cash-cash_like_items+preferred_equity+nci",
        "100% diluted offer. Confirm non-overlapping balances and explicit zeros. No acquired-block price.",
        positive=("fully_diluted_shares",),
        domain=_magnitudes,
        complete=True,
        variant="full_diluted_bridge",
    ),
    Spec(
        60,
        "exchange_ratio",
        "Exchange ratio",
        "Buyer shares per target share for fixed dollar stock value.",
        {
            "stock_value_per_target_share": TARGET_PRICE,
            "buyer_share_price": BUYER_PRICE,
        },
        "ratio",
        "stock_value_per_target_share/buyer_share_price",
        "Same-date floating ratio tagged with the buyer share class. Exclude collars. For a fixed ratio bind the contract directly in 64.",
        positive=("buyer_share_price", "stock_value_per_target_share"),
        variant="fixed_value",
        check=_issued_class,
    ),
    Spec(
        61,
        "stock_consideration",
        "Stock consideration",
        "Value of buyer shares delivered to target holders.",
        {"new_shares_issued": BUYER_COUNT, "buyer_share_price": BUYER_PRICE},
        "money",
        "new_shares_issued*buyer_share_price",
        "Use the agreed measurement date. Exclude financing shares and cash in lieu.",
        domain=_magnitudes,
        variant="issued_shares",
    ),
    Spec(
        62,
        "cash_consideration",
        "Cash consideration",
        "Cash component for participating target shares.",
        {"cash_per_target_share": TARGET_PRICE, "shares_acquired": TARGET_COUNT},
        "money",
        "cash_per_target_share*shares_acquired",
        "Uniform cash component. No holder elections, earnouts or fees.",
        domain=_magnitudes,
    ),
    Spec(
        63,
        "mixed_consideration",
        "Total mixed consideration",
        "Total stock and cash transferred for the acquired block.",
        {"stock_consideration": BUYER, "cash_consideration": TARGET},
        "money",
        "stock_consideration+cash_consideration",
        "Same close and block. Exclude assumed debt and contingent payments.",
        domain=_magnitudes,
        variant="cash_plus_stock",
    ),
    Spec(
        64,
        "new_shares_issued",
        "New shares issued",
        "Buyer shares delivered under the exchange terms.",
        {
            "shares_acquired": TARGET_COUNT,
            "exchange_ratio": Input("ratio", "instant", party="buyer", share=True),
        },
        "count",
        "shares_acquired*exchange_ratio",
        "Use fixed contractual or settled floating ratio for stock-eligible shares. Exclude fractional settlement.",
        positive=("shares_acquired", "exchange_ratio"),
        variant="settled_ratio",
        check=_issued_class,
    ),
    Spec(
        65,
        "pro_forma_ownership",
        "Pro forma ownership percentage",
        "Post-close common ownership of target sellers.",
        {"new_shares_issued": BUYER_COUNT, "buyer_pre_deal_shares": BUYER_COUNT},
        "ratio",
        "new_shares_issued/(buyer_pre_deal_shares+new_shares_issued)",
        "One class at closing. No other issuance, cancellations or prior cross-holdings.",
        positive=("buyer_pre_deal_shares",),
        nonnegative=("new_shares_issued",),
        variant="seller_stake",
    ),
    Spec(
        66,
        "fully_diluted_shares",
        "Fully diluted shares outstanding",
        "Basic outstanding shares plus net incremental shares.",
        {"basic_shares": TARGET_COUNT},
        "count",
        "basic_shares + sum(incremental_shares)",
        "Complete incremental_shares schedule of named net dilution components. "
        "Review exercise proceeds and conversions separately. No weighted-average EPS denominator.",
        positive=("basic_shares",),
        domain=_magnitudes,
        expand=_lines,
        expression=_line_sum,
        complete=True,
        variant="net_incremental",
    ),
    Spec(
        67,
        "stake_acquired",
        "Percentage stake acquired",
        "Acquired share count as a fraction of outstanding common shares.",
        {"shares_acquired": TARGET_COUNT, "basic_shares": TARGET_COUNT},
        "ratio",
        "shares_acquired/basic_shares",
        "One class, existing shares only. No voting-right adjustments or primary issuance.",
        positive=("basic_shares",),
        nonnegative=("shares_acquired",),
        domain=_stake,
        variant="basic",
    ),
    Spec(
        68,
        "nwc_adjustment",
        "Net working capital adjustment",
        "Seller price adjustment for excess or deficient working capital.",
        {"closing_nwc": TARGET, "nwc_peg": TARGET},
        "money",
        "closing_nwc-nwc_peg",
        "Same closing perimeter and contractual exclusions. Dollar-for-dollar with no collar.",
        variant="actual_less_peg",
    ),
    Spec(
        69,
        "net_debt_adjustment",
        "Net debt adjustment",
        "Seller price reduction for net debt above the agreed reference.",
        {"reference_net_debt": TARGET, "closing_net_debt": TARGET},
        "money",
        "reference_net_debt-closing_net_debt",
        "Same closing perimeter and debt-like definitions. Net cash is valid. No collar.",
        variant="reference_less_actual",
    ),
    Spec(
        70,
        "closing_purchase_price",
        "Final closing purchase price",
        "Final amount paid to seller after signed true-ups.",
        {
            "base_purchase_price": TARGET,
            "nwc_adjustment": TARGET,
            "net_debt_adjustment": TARGET,
        },
        "money",
        "base_purchase_price+nwc_adjustment+net_debt_adjustment",
        "Confirm only these two adjustments apply and neither is embedded in base. No contingent payments.",
        complete=True,
        variant="two_true_ups",
    ),
    Spec(
        71,
        "total_sources",
        "Total sources of funds",
        "Gross financing available at close.",
        {},
        "money",
        "sum(sources)",
        "Complete sources schedule of nonnegative named funding amounts. No subtotals.",
        expand=_lines,
        expression=_line_sum,
        domain=_magnitudes,
        complete=True,
        variant="gross",
    ),
    Spec(
        72,
        "total_uses",
        "Total uses of funds",
        "Gross funding required at close.",
        {},
        "money",
        "sum(uses)",
        "Complete uses schedule of nonnegative named applications. No subtotals.",
        expand=_lines,
        expression=_line_sum,
        domain=_magnitudes,
        complete=True,
        variant="gross",
    ),
    Spec(
        73,
        "sources_uses_balance",
        "Sources and uses balance",
        "Residual funds after all uses at closing.",
        {"total_sources": COMBINED, "total_uses": COMBINED},
        "money",
        "total_sources-total_uses",
        "A balanced close requires exact zero before display rounding. No automatic balancing plug.",
        nonnegative=("total_sources", "total_uses"),
        domain=_balance,
        repair=False,
        variant="zero_residual",
    ),
    Spec(
        74,
        "incremental_interest_expense",
        "Incremental interest expense",
        "Full-year pretax interest from a single incremental borrowing.",
        {
            "incremental_debt": COMBINED,
            "annual_interest_rate": Input("ratio", "flow", party="combined"),
        },
        "money",
        "incremental_debt*annual_interest_rate",
        "Opening principal times annual rate over the next full year. Constant balance. No fees or refinancing savings.",
        nonnegative=("incremental_debt",),
        period="custom",
        check=_interest,
        mixed=True,
        variant="simple_full_year",
    ),
    Spec(
        75,
        "pro_forma_net_debt",
        "Pro forma net debt",
        "Combined debt less available cash after financing and closing cash movements.",
        {
            "buyer_net_debt": Input(time="instant", concept="net_debt", party="buyer"),
            "target_net_debt": Input(
                time="instant", concept="net_debt", party="target"
            ),
            "debt_issued": COMBINED,
            "debt_repaid": COMBINED,
            "change_in_cash": COMBINED,
        },
        "money",
        "buyer_net_debt+target_net_debt+debt_issued-debt_repaid-change_in_cash",
        "Full consolidation. Signed change_in_cash is closing cash minus pooled pre-close cash, including financing. "
        "Use same-date closing bridge amounts. No separate purchase-price deduction.",
        nonnegative=("debt_issued", "debt_repaid"),
        complete=True,
        variant="closing_bridge",
    ),
    Spec(
        76,
        "pro_forma_leverage",
        "Pro forma leverage",
        "Post-deal net debt relative to combined annual EBITDA.",
        {"pro_forma_net_debt": COMBINED, "pro_forma_ebitda": Input(party="combined")},
        "multiple",
        "pro_forma_net_debt/pro_forma_ebitda",
        "Match year end to debt date. Positive annual EBITDA. Negative net debt is permitted. No covenant add-backs.",
        positive=("pro_forma_ebitda",),
        period="end",
        check=_leverage,
        variant="net_debt_ebitda",
    ),
]
