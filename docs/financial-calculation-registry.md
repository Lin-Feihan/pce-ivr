# Financial calculation registry

[Executable definitions](../pce/registry) · [Request schema](../templates/request.schema.json) · [Verification](verification.md) · [Review](review.md) · [Report pipeline](pipeline.md)

The registry covers 98 calculations. Each ID identifies the specific method below. A reviewer supplies the definition, evidence and any transaction or scenario policy. Verification establishes only the checks selected for this claim version. It cannot infer missing amounts, choose a valuation method from prose, validate the economics of a forecast, or decide whether to invest.

## Using a definition

1. Select `Calculation.formula` and record the confirmed `definition_source`. Each definition supports the listed variant. Omitting `variant` selects that single method. Supply the exact variant name when explicit selection is needed. Unknown methods require review. In a report the task supplies policy and the item supplies the reported formula, observations, inputs and result.
2. Bind **every** input role to a fact ID in `inputs`. Provide the corresponding claim fact, independent reviewed evidence field, binding and `used_version`. In the report pipeline a role can point to a certified upstream calculation with an exact, fully annotated result. The pipeline retains citations and rebuilds the dependency graph each round. It does not treat a rounded display value as an exact source.
3. Record the actual derivation in `observed` using canonical role names. Leave it absent if unseen. Use `pce.calc.expression(calculation)` to inspect the reference, never to fill in a missing observation. Supply the result in its reported unit. Set `precision[formula_id]` if rounding is authorized.
4. Select rules explicitly. For a structured calculation use `certify` for the baseline or `review` with a `Review` policy for C1, C3 and C5. A report calculation requires C1, C4 and C7 and their prerequisites. Code is checked when requested. Only the report runner builds same-round upstream proofs.

```python
from pce.registry import REGISTRY, definition
from pce.calc import expression, recompute

# ctx is an already populated VerificationContext.
c = ctx.claim.calculation
spec, required = definition(c)
print(spec.name, required, spec.output, expression(c))
normalized_value = recompute(c, ctx.claim.facts)  # arithmetic only
```

## Verification boundaries

| Rule | What the verifier checks |
| --- | --- |
| C1 | Objective-specific allowlist, required comparisons in the method policy, optional component uniqueness, registered concepts, basis and economic domain. A policy comparison alone cannot establish that sources are suitable. |
| C2 | Required roles, distinct facts and source fields, exact normalized values, baseline dates, F2 and T4.1 including source versions. Report checks also use F4 and F7. |
| C3 | Direct forecast and assumption inputs add C3 to C7. On the calculation, key scenario constraints and observations by input **role**. Kind, unit, displayed number and cited evidence must match the bound input. Use the same scale as the fact. Reviewed excerpts, permitted sources, bounds and ordering still apply. Derived inputs inherit upstream checks. Baseline-only certification cannot clear a deferred C3. |
| C4 | Canonical notation ignoring whitespace, selected equivalent growth forms, and explicit errors such as inverted ratios and incorrect signs. Unfamiliar alternatives stay unresolved. |
| C5 | Up to 512 ASCII characters, role names, parentheses, integer constants 0–10000 and binary `+ - * /`. Compares normalized arithmetic and requires the same syntax tree. A counterexample fails. Unproven equivalence, calls, general code, CAGR, IRR, payback and longer expressions stay unresolved. No Python execution. |
| C6 | Dimensions, currency, scale, party, reporting scope, result attribution, measurement period, valuation date and relevant accounting bases. Entity aliases use the context mapping. Multi-party results require an entity consistent with the formula's permitted roles. |
| C7 | Recomputes the selected method after verified inputs and accounting checks. C4 is independent. C7.1 requires C4 and checks the reported arithmetic without clearing input sourcing, dates or economic validity. |

An explicit contradiction gives **FAIL**. Insufficient evidence, an unsupported variant, a non-meaningful ratio base or an ambiguous return gives **UNRESOLVED**. Failed prerequisites can leave dependents **BLOCKED**. Unexpected verifier exceptions are **SYSTEM_ERROR**. A **PASS** is local to its rule. Missing or inapplicable checks cannot grant broader certification.

Only methods marked eligible below permit a C7 value correction. New methods require a passing C4 and a representable expected value. The six legacy methods retain correction when the formula is unseen, subject to the original safeguards. A failed formula prevents correction. Report edits additionally require the existing unique numeric anchor and revalidation. The engine cannot repair assumptions, missing components, dates or methodologies by guessing.

## Data conventions

- Roles default to the concept of the same name. In each entry brackets show the dimension, timing and any special requirements. `concept=...` overrides the role name. `buyer`, `target` and `combined` denote `FinancialFact.role`. `class` requires matching `share_class` within that party. `pre/post` denote tax basis and `firm/equity` denote ownership. Result concepts default to the ID unless an alternative is listed.
- Use `kind` of `historical` (legacy default), `forecast` or `assumption` consistently in the fact and evidence. Forecast projections must remain labelled as such. Use `measure` for distinctions such as `reported`, `adjusted` and `run_rate`. Synergies 77–79 and 81–86 use a full FY/CY forecast and require a forecast result. Review supporting explanations for overlap, realization and purchase accounting.
- Money and per-share figures require currency. No FX conversion. Use scale one, thousand, million or billion for money and count. Inputs in percent divide by 100. A ratio of 0.1 equals 10 percent. Delta units are percentage points or basis points. Multiples, years and days have their own dimensions. Negative net debt, losses and signed changes remain meaningful where the chosen method allows them.
- An instant needs an end date. A flow needs inclusive start and end dates and a duration label (`FY`, `CY`, `Q`, `YTD`, `TTM`, `LTM`, `interval`). Use `interval` for the CAGR span. The default requires an identical period or instant. Closing-date leverage pairs an instant with the end of an annual flow. Other exceptions appear below. No automated fiscal calendar reconciliation.
- For closing leverage (26, 27, 76), the debt date must match the EBITDA close and any supplied `valuation_date`. For annual valuation methods (44, 46–52), the pricing observation anchors the valuation date. A forward flow can cover a later year under the stated forecast policy. A result marked `instant` reports the observation date. A duration ordinarily identifies the full measurement window, including the start date.
- Use `result.measurement_period` only for an explicitly reported flow basis. A Q4 observation with trailing earnings can use `period="Q"` and `measurement_period="LTM"` (`TTM` is equivalent). A quarter label alone against annual earnings needs review. Explicit quarterly earnings against annual inputs fail. A quarter-end date by itself does not establish quarterly earnings.
- Multi-party results must name the entity. Supply `result.role` when the identity is ambiguous. Buyer-share exchange and issuance (60, 64) belong to the buyer, pro forma net debt and operating results (75, 82–84) to the evidenced combined company, EPS accretion (86) to the buyer or combined company, and buyer surplus (87) to the buyer. Only mixed consideration (63) permits additional participants through reviewed policy.
- Calculations use exact fractions after normalization. CAGR uses 120-digit decimal roots and IRR uses bounded bisection with exact polynomial signs and absolute bracket width below 1e-70. Supply half-up or half-even rounding for nonexact roots. For all methods precision defaults to exact, with optional `half_up` or `half_even` at 0–18 places **in the output unit**. There is no global tolerance. A method's precision policy never authorizes rounding upstream inputs.
- A **complete** entry requires `adjustments_complete=true` after review. Explicit zeros need evidence. Signed `adjustments` map additional role names to +1 or −1 in the selected direction, sorted by name. For example, an EV bridge with cash and debt has canonical form `equity_value-cash+debt`. Net debt replaces gross debt and cash. Identify preferred stock, non-controlling interests and bespoke claims separately where applicable. Contractual definitions govern closing signs and exclusions.
- `schedules` maps each named group to an ordered list of unique role names, e.g. `{"flows":["year_one","year_two"]}`. Include every name in `inputs` and supply each fact separately. Use up to 128 extra roles in total, each a lowercase identifier up to 64 characters. Schedules and signed adjustment maps are separate methods. Formulas below use sums as shorthand. The executable canonical expression expands schedules in order. For example, two FCFF flows in PV yield `(year_one+(year_two)/(1+wacc))/(1+wacc)`.
- Annual cash flow schedules have 1–64 consecutive full years starting the day after `valuation_date`. That date is time zero. Discounting uses annual effective rates above −100%. For 80, 91–93 and 95 set matching `prices` (`nominal` or `real`) for every input. No stub periods, mid-year convention, varying discount curve, XIRR, or unusual financing cash-flow sign patterns. Review the sustainability of growth and consistency of assumptions across separate calculations.

## A · Profitability analysis

### 01 · Gross Margin · `gross_margin`

Gross profit per unit of revenue.

- **Formula** `gross_profit/revenue` → `ratio`
- **Inputs** `gross_profit` [money, flow], `revenue` [money, flow]
- **Method and limits** `standard` · Use reported gross profit and positive revenue. C7 repair eligible.

### 02 · Operating Margin · `operating_margin`

Operating income per unit of revenue.

- **Formula** `operating_income/revenue` → `ratio`
- **Inputs** `operating_income` [money, flow], `revenue` [money, flow]
- **Method and limits** `standard` · Use reported operating income and positive revenue. C7 repair eligible.

### 03 · EBITDA Margin · `ebitda_margin`

Unadjusted EBITDA per unit of revenue.

- **Formula** `ebitda/revenue` → `ratio`
- **Inputs** `ebitda` [money, flow], `revenue` [money, flow]
- **Method and limits** `standard` · Use positive revenue and exclude adjusted EBITDA. C7 repair eligible.

### 04 · Net Profit Margin · `net_margin`

Net income per unit of revenue.

- **Formula** `net_income/revenue` → `ratio`
- **Inputs** `net_income` [money, flow], `revenue` [money, flow]
- **Method and limits** `standard` · Same reporting perimeter and positive revenue. C7 repair eligible.

### 05 · Return on Assets · `roa`

Period net_income earned per unit of average total_assets.

- **Formula** `net_income/((opening+closing)/2)` → `ratio`
- **Inputs** `net_income` [money, flow], `opening` [money, instant, concept=total_assets], `closing` [money, instant, concept=total_assets]
- **Method and limits** `average_balance` · Simple positive average of prior close and period end. No annualization. C7 repair eligible.

### 06 · Return on Equity · `roe`

Period common_net_income earned per unit of average common_equity.

- **Formula** `common_net_income/((opening+closing)/2)` → `ratio`
- **Inputs** `common_net_income` [money, flow], `opening` [money, instant, concept=common_equity], `closing` [money, instant, concept=common_equity]
- **Method and limits** `average_balance` · Simple positive average of prior close and period end. No annualization. C7 repair eligible.

### 07 · Return on Invested Capital · `roic`

Period nopat earned per unit of average invested_capital.

- **Formula** `nopat/((opening+closing)/2)` → `ratio`
- **Inputs** `nopat` [money, flow], `opening` [money, instant, concept=invested_capital], `closing` [money, instant, concept=invested_capital]
- **Method and limits** `average_balance` · Simple positive average of prior close and period end. No annualization. C7 repair eligible.

### 08 · EBIT · `ebit`

Earnings before interest and income taxes.

- **Formula** `net_income+net_interest_expense+income_tax_expense` → `money`
- **Inputs** `net_income` [money, flow], `net_interest_expense` [money, flow], `income_tax_expense` [money, flow]
- **Method and limits** `standard` · Consolidated net income. Expenses positive, benefits and net interest income negative. C7 repair eligible.

### 09 · EBITDA · `ebitda`

EBIT before depreciation and amortization.

- **Formula** `ebit+depreciation_amortization` → `money`
- **Inputs** `ebit` [money, flow], `depreciation_amortization` [money, flow]
- **Method and limits** `standard` · Only add back nonnegative charges already deducted in EBIT. Nonnegative `depreciation_amortization`. C7 repair eligible.

### 10 · Adjusted EBITDA · `adjusted_ebitda`

EBITDA normalized by reviewed inclusions and exclusions.

- **Formula** `ebitda ± adjustments` → `money`
- **Inputs** `ebitda` [money, flow], signed adjustments [money, flow, magnitudes]
- **Method and limits** `standard` · Signed policy applied to nonnegative amounts in sorted role order. Reviewer establishes eligibility. Complete policy required. C7 repair disabled.

## B · Growth analysis

### 11 · Revenue Growth · `growth`

Relative change in revenue from a positive base.

- **Formula** `(current_revenue-prior_revenue)/prior_revenue` → `ratio`
- **Inputs** `current_revenue` [money, flow, concept=revenue], `prior_revenue` [money, flow, concept=revenue]
- **Method and limits** `standard` · Aligned year-on-year or consecutive comparable durations. Positive `prior_revenue`. C7 repair eligible.

### 12 · Gross Profit Growth · `gross_profit_growth`

Relative change in gross profit from a positive base.

- **Formula** `(current_gross_profit-prior_gross_profit)/prior_gross_profit` → `ratio`
- **Inputs** `current_gross_profit` [money, flow, concept=gross_profit], `prior_gross_profit` [money, flow, concept=gross_profit]
- **Method and limits** `standard` · Aligned year-on-year or consecutive comparable durations. Positive `prior_gross_profit`. C7 repair eligible.

### 13 · EBITDA Growth · `ebitda_growth`

Relative change in ebitda from a positive base.

- **Formula** `(current_ebitda-prior_ebitda)/prior_ebitda` → `ratio`
- **Inputs** `current_ebitda` [money, flow, concept=ebitda], `prior_ebitda` [money, flow, concept=ebitda]
- **Method and limits** `standard` · Aligned year-on-year or consecutive comparable durations. Positive `prior_ebitda`. C7 repair eligible.

### 14 · Net Income Growth · `net_income_growth`

Relative change in net income from a positive base.

- **Formula** `(current_net_income-prior_net_income)/prior_net_income` → `ratio`
- **Inputs** `current_net_income` [money, flow, concept=net_income], `prior_net_income` [money, flow, concept=net_income]
- **Method and limits** `standard` · Aligned year-on-year or consecutive comparable durations. Positive `prior_net_income`. C7 repair eligible.

### 15 · EPS Growth · `eps_growth`

Relative change in eps from a positive base.

- **Formula** `(current_eps-prior_eps)/prior_eps` → `ratio`
- **Inputs** `current_eps` [per_share, flow, concept=diluted_eps, class], `prior_eps` [per_share, flow, concept=diluted_eps, class]
- **Method and limits** `standard` · Aligned year-on-year or consecutive comparable durations. Diluted EPS only. Positive `prior_eps`. C7 repair eligible.

### 16 · Compound Annual Growth Rate · `cagr`

Annualized compound change in annual revenue.

- **Formula** `(end_revenue/start_revenue)^(1/years)-1` → `ratio`
- **Inputs** `start_revenue` [money, flow, concept=revenue], `end_revenue` [money, flow, concept=revenue], `years` [years, flow]
- **Method and limits** `revenue` · Positive revenue. Whole calendar years measured between closing dates. Positive `start_revenue`, `end_revenue`, `years`. C7 repair disabled.

### 17 · Last Twelve Months · `ltm`

Trailing revenue after replacing last year's comparable stub.

- **Formula** `full_year+current_ytd-prior_ytd` → `money` as `revenue`
- **Inputs** `full_year` [money, flow, concept=revenue], `current_ytd` [money, flow, concept=revenue], `prior_ytd` [money, flow, concept=revenue]
- **Method and limits** `revenue` · Full fiscal or calendar year and matching YTD cutoffs. No week-based stubs. C7 repair eligible.

### 18 · Margin Change · `margin_change`

Absolute change in operating margin.

- **Formula** `current_margin-prior_margin` → `delta`
- **Inputs** `current_margin` [ratio, flow, concept=operating_margin], `prior_margin` [ratio, flow, concept=operating_margin]
- **Method and limits** `operating_margin` · Aligned year-on-year or consecutive comparable periods. Report in pp or bps. C7 repair eligible.

## C · Balance sheet, liquidity and leverage

### 19 · Current Ratio · `current_ratio`

Current assets per unit of current liabilities.

- **Formula** `current_assets/current_liabilities` → `multiple`
- **Inputs** `current_assets` [money, instant], `current_liabilities` [money, instant]
- **Method and limits** `standard` · Positive current liabilities. Positive `current_liabilities`. Nonnegative `current_assets`. C7 repair eligible.

### 20 · Quick Ratio · `quick_ratio`

Near-liquid assets available per unit of current liabilities.

- **Formula** `(cash+marketable_securities+net_receivables)/current_liabilities` → `multiple`
- **Inputs** `cash` [money, instant], `marketable_securities` [money, instant], `net_receivables` [money, instant], `current_liabilities` [money, instant]
- **Method and limits** `standard` · Unrestricted cash including equivalents. Exclude overlaps, inventory and prepayments. Positive `current_liabilities`. Nonnegative `cash`, `marketable_securities`, `net_receivables`. C7 repair eligible.

### 21 · Cash Ratio · `cash_ratio`

Immediate cash coverage of current liabilities.

- **Formula** `cash/current_liabilities` → `multiple`
- **Inputs** `cash` [money, instant], `current_liabilities` [money, instant]
- **Method and limits** `standard` · Unrestricted cash and equivalents only. Positive current liabilities. Positive `current_liabilities`. Nonnegative `cash`. C7 repair eligible.

### 22 · Total Liabilities to Total Assets · `liabilities_to_assets`

Liabilities as a fraction of assets.

- **Formula** `total_liabilities/total_assets` → `ratio`
- **Inputs** `total_liabilities` [money, instant], `total_assets` [money, instant]
- **Method and limits** `standard` · Positive assets. May exceed 100% with negative equity. Positive `total_assets`. Nonnegative `total_liabilities`. C7 repair eligible.

### 23 · Debt to Equity · `debt_to_equity`

Interest-bearing debt per unit of book equity.

- **Formula** `total_debt/book_equity` → `multiple`
- **Inputs** `total_debt` [money, instant], `book_equity` [money, instant]
- **Method and limits** `standard` · Positive book equity only. Excludes operating liabilities. Positive `book_equity`. Nonnegative `total_debt`. C7 repair eligible.

### 24 · Total Interest-Bearing Debt · `total_debt`

Gross current and noncurrent borrowings.

- **Formula** `current_debt+noncurrent_debt` → `money`
- **Inputs** `current_debt` [money, instant], `noncurrent_debt` [money, instant]
- **Method and limits** `standard` · Current maturities only in current debt. Apply one reviewed lease perimeter. Nonnegative `current_debt`, `noncurrent_debt`. C7 repair eligible.

### 25 · Net Debt · `net_debt`

Gross borrowings less available cash.

- **Formula** `total_debt-cash` → `money`
- **Inputs** `total_debt` [money, instant], `cash` [money, instant]
- **Method and limits** `standard` · Unrestricted cash and equivalents. Negative results denote net cash. Nonnegative `total_debt`, `cash`. C7 repair eligible.

### 26 · Total Debt to EBITDA · `debt_to_ebitda`

Gross leverage at period close.

- **Formula** `total_debt/ebitda` → `multiple`
- **Inputs** `total_debt` [money, instant], `ebitda` [money, flow]
- **Method and limits** `standard` · Positive unadjusted annual or trailing EBITDA. Positive `ebitda`. Nonnegative `total_debt`. C7 repair eligible.

### 27 · Net Debt to EBITDA · `net_debt_to_ebitda`

Net leverage at period close.

- **Formula** `net_debt/ebitda` → `multiple`
- **Inputs** `net_debt` [money, instant], `ebitda` [money, flow]
- **Method and limits** `standard` · Positive unadjusted annual or trailing EBITDA. Net cash allowed. Positive `ebitda`. C7 repair eligible.

### 28 · Interest Coverage Ratio · `interest_coverage`

EBIT coverage of gross interest expense.

- **Formula** `ebit/interest_expense` → `multiple`
- **Inputs** `ebit` [money, flow], `interest_expense` [money, flow]
- **Method and limits** `standard` · Expense is a positive magnitude. Losses may give negative coverage. Positive `interest_expense`. C7 repair eligible.

### 29 · Debt Service Coverage Ratio · `dscr`

Cash available to cover scheduled debt service.

- **Formula** `cfads/(cash_interest+scheduled_principal)` → `multiple`
- **Inputs** `cfads` [money, flow], `cash_interest` [money, flow], `scheduled_principal` [money, flow]
- **Method and limits** `standard` · Use pre-service CFADS and nonnegative contractual obligations with a positive sum. Nonnegative `cash_interest`, `scheduled_principal`. C7 repair eligible.

### 30 · Net Working Capital · `nwc`

Current resources less current obligations.

- **Formula** `current_assets-current_liabilities` → `money`
- **Inputs** `current_assets` [money, instant], `current_liabilities` [money, instant]
- **Method and limits** `standard` · Balance sheet definition including current financing. Negative NWC allowed. Nonnegative `current_assets`, `current_liabilities`. C7 repair eligible.

## D · Cash flow and operating efficiency

### 31 · Free Cash Flow · `fcf`

Operating cash flow remaining after capital expenditures.

- **Formula** `cfo-capex` → `money`
- **Inputs** `cfo` [money, flow], `capex` [money, flow]
- **Method and limits** `standard` · Reported CFO and nonnegative capex outlay. Nonnegative `capex`. C7 repair eligible.

### 32 · Free Cash Flow to Firm · `fcff`

Unlevered cash flow after operating reinvestment.

- **Formula** `nopat+depreciation_amortization-capex-change_in_operating_nwc` → `money`
- **Inputs** `nopat` [money, flow], `depreciation_amortization` [money, flow], `capex` [money, flow], `change_in_operating_nwc` [money, flow]
- **Method and limits** `standard` · Only D&A as noncash charge. Positive capex outlay and operating NWC increases consume cash. Nonnegative `capex`, `depreciation_amortization`. C7 repair eligible.

### 33 · Free Cash Flow to Equity · `fcfe`

Levered cash after reinvestment and net borrowing.

- **Formula** `cfo-capex+net_borrowing` → `money`
- **Inputs** `cfo` [money, flow], `capex` [money, flow], `net_borrowing` [money, flow]
- **Method and limits** `standard` · CFO after cash interest. Positive capex outlay. Borrowings less repayments. Nonnegative `capex`. C7 repair eligible.

### 34 · Cash Conversion Ratio · `cash_conversion_ratio`

Operating cash flow per unit of net income.

- **Formula** `cfo/net_income` → `multiple`
- **Inputs** `cfo` [money, flow], `net_income` [money, flow]
- **Method and limits** `standard` · Positive net income only. Excludes FCF-based definitions. Positive `net_income`. C7 repair eligible.

### 35 · Capital Expenditure to Revenue · `capex_to_revenue`

Capital spending as a share of revenue.

- **Formula** `capex/revenue` → `ratio`
- **Inputs** `capex` [money, flow], `revenue` [money, flow]
- **Method and limits** `standard` · Nonnegative gross outlay and positive revenue. Positive `revenue`. Nonnegative `capex`. C7 repair eligible.

### 36 · Days Sales Outstanding · `dso`

Average net_receivables expressed in days of credit_sales.

- **Formula** `((opening+closing)/2)*days/credit_sales` → `days`
- **Inputs** `opening` [money, instant, concept=net_receivables], `closing` [money, instant, concept=net_receivables], `credit_sales` [money, flow], `days` [days, flow]
- **Method and limits** `actual_days` · Two-point average. Use actual inclusive period days and a positive flow. Positive `credit_sales`, `days`. Nonnegative `opening`, `closing`. C7 repair eligible.

### 37 · Days Inventory Outstanding · `dio`

Average inventory expressed in days of cost_of_goods_sold.

- **Formula** `((opening+closing)/2)*days/cost_of_goods_sold` → `days`
- **Inputs** `opening` [money, instant, concept=inventory], `closing` [money, instant, concept=inventory], `cost_of_goods_sold` [money, flow], `days` [days, flow]
- **Method and limits** `actual_days` · Two-point average. Use actual inclusive period days and a positive flow. Positive `cost_of_goods_sold`, `days`. Nonnegative `opening`, `closing`. C7 repair eligible.

### 38 · Days Payable Outstanding · `dpo`

Average trade_payables expressed in days of credit_purchases.

- **Formula** `((opening+closing)/2)*days/credit_purchases` → `days`
- **Inputs** `opening` [money, instant, concept=trade_payables], `closing` [money, instant, concept=trade_payables], `credit_purchases` [money, flow], `days` [days, flow]
- **Method and limits** `actual_days` · Two-point average. Use actual inclusive period days and a positive flow. Positive `credit_purchases`, `days`. Nonnegative `opening`, `closing`. C7 repair eligible.

### 39 · Cash Conversion Cycle · `ccc`

Inventory and collection time net of supplier credit.

- **Formula** `dso+dio-dpo` → `days`
- **Inputs** `dso` [days, flow], `dio` [days, flow], `dpo` [days, flow]
- **Method and limits** `standard` · Use one day-count convention. Negative cycles allowed. Nonnegative `dso`, `dio`, `dpo`. C7 repair eligible.

### 40 · Change in Net Working Capital · `change_in_nwc`

Closing NWC less opening NWC.

- **Formula** `closing-opening` → `money`
- **Inputs** `opening` [money, instant, concept=nwc], `closing` [money, instant, concept=nwc]
- **Method and limits** `standard` · Balance sheet NWC increase is positive. Not an operating cash flow adjustment. C7 repair eligible.

## E · Corporate valuation

### 41 · Equity value / market capitalization · `market_cap`

Market value of outstanding common shares.

- **Formula** `share_price*basic_shares` → `money` as `equity_value`
- **Inputs** `share_price` [per_share, instant, class], `basic_shares` [count, instant, class]
- **Method and limits** `basic` · One common class at one date. Exclude treasury shares and potential dilution. Positive `basic_shares`. Nonnegative `share_price`. C7 repair eligible.

### 42 · Equity value to enterprise value · `to_ev`

Reconcile common equity and operating asset values.

- **Formula** `equity_value + signed adjustments` → `money` as `enterprise_value`
- **Inputs** `equity_value` [money, instant], signed adjustments [money, instant]
- **Method and limits** `signed_bridge` · Complete same-date bridge. Add debt, preferred and NCI and subtract cash for EV. Reverse for equity. Net debt replaces debt and cash. Review bespoke items for overlap. Complete policy required. C7 repair eligible.

### 43 · Enterprise value to equity value · `to_equity`

Reconcile common equity and operating asset values.

- **Formula** `enterprise_value + signed adjustments` → `money` as `equity_value`
- **Inputs** `enterprise_value` [money, instant], signed adjustments [money, instant]
- **Method and limits** `signed_bridge` · Complete same-date bridge. Add debt, preferred and NCI and subtract cash for EV. Reverse for equity. Net debt replaces debt and cash. Review bespoke items for overlap. Complete policy required. C7 repair eligible.

### 44 · Price to earnings (P/E) · `price_earnings`

Common equity value per unit of earnings attributable to common shareholders.

- **Formula** `equity_value/common_net_income` → `multiple`
- **Inputs** `equity_value` [money, instant], `common_net_income` [money, flow]
- **Method and limits** `aggregate_annual` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Positive `common_net_income`. C7 repair eligible.

### 45 · Price to book (P/B) · `price_book`

Market value per unit of common book equity.

- **Formula** `equity_value/common_book_equity` → `multiple`
- **Inputs** `equity_value` [money, instant], `common_book_equity` [money, instant]
- **Method and limits** `aggregate` · Same-date positive common book value, excluding preferred and NCI. Positive `common_book_equity`. C7 repair eligible.

### 46 · Price to sales (P/S) · `price_sales`

Common equity value relative to consolidated sales. Sensitive to capital structure.

- **Formula** `equity_value/revenue` → `multiple`
- **Inputs** `equity_value` [money, instant], `revenue` [money, flow]
- **Method and limits** `aggregate_annual` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Positive `revenue`. C7 repair eligible.

### 47 · EV / Revenue · `ev_revenue`

Enterprise value per unit of consolidated revenue.

- **Formula** `enterprise_value/revenue` → `multiple`
- **Inputs** `enterprise_value` [money, instant], `revenue` [money, flow]
- **Method and limits** `aggregate_annual` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Positive `revenue`. C7 repair eligible.

### 48 · EV / EBITDA · `ev_ebitda`

Enterprise value per unit of unadjusted EBITDA.

- **Formula** `enterprise_value/ebitda` → `multiple`
- **Inputs** `enterprise_value` [money, instant], `ebitda` [money, flow]
- **Method and limits** `aggregate_annual` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Positive `ebitda`. C7 repair eligible.

### 49 · EV / EBIT · `ev_ebit`

Enterprise value per unit of unadjusted EBIT.

- **Formula** `enterprise_value/ebit` → `multiple`
- **Inputs** `enterprise_value` [money, instant], `ebit` [money, flow]
- **Method and limits** `aggregate_annual` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Positive `ebit`. C7 repair eligible.

### 50 · Free cash flow yield · `fcf_yield`

Cash flow available to equity relative to common equity value.

- **Formula** `fcfe/equity_value` → `ratio`
- **Inputs** `fcfe` [money, flow], `equity_value` [money, instant]
- **Method and limits** `fcfe` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Negative FCFE is meaningful. Exclude FCFF. Positive `equity_value`. C7 repair eligible.

### 51 · Implied enterprise value from multiples · `implied_ev`

Apply a selected ev_ebitda multiple to the subject's earnings.

- **Formula** `ev_ebitda*ebitda` → `money` as `enterprise_value`
- **Inputs** `ev_ebitda` [multiple, instant], `ebitda` [money, flow]
- **Method and limits** `selected_annual_multiple` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Peer selection and matching multiple basis require review. Positive `ev_ebitda`, `ebitda`. C7 repair eligible.

### 52 · Implied equity value from multiples · `implied_equity`

Apply a selected price_earnings multiple to the subject's earnings.

- **Formula** `price_earnings*common_net_income` → `money` as `equity_value`
- **Inputs** `price_earnings` [multiple, instant], `common_net_income` [money, flow]
- **Method and limits** `selected_annual_multiple` · Use a full year ending on the valuation date or a future FY/CY forecast with explicit valuation_date. No stubs or blended periods. Peer selection and matching multiple basis require review. Positive `price_earnings`, `common_net_income`. C7 repair eligible.

### 53 · Implied share price · `implied_share_price`

Diluted common equity value per diluted share.

- **Formula** `equity_value/fully_diluted_shares` → `per_share`
- **Inputs** `equity_value` [money, instant, class], `fully_diluted_shares` [count, instant, class]
- **Method and limits** `fully_diluted` · Require a matched diluted numerator and share count at the same date. No option pricing. Positive `fully_diluted_shares`. Nonnegative `equity_value`. C7 repair eligible.

### 54 · Implied upside / downside · `implied_upside`

Signed implied price return excluding dividends.

- **Formula** `(implied_share_price-share_price)/share_price` → `ratio`
- **Inputs** `implied_share_price` [per_share, instant, class], `share_price` [per_share, instant, class]
- **Method and limits** `price_return` · Same valuation date and share class. No delay or total return adjustment. Positive `share_price`. Nonnegative `implied_share_price`. C7 repair eligible.

## F · Purchase price and transaction structure

### 55 · Acquisition premium · `premium`

Offer relative to the unaffected price.

- **Formula** `(offer_price-unaffected_price)/unaffected_price` → `ratio`
- **Inputs** `offer_price` [per_share, instant], `unaffected_price` [per_share, instant, historical]
- **Method and limits** `unaffected_price` · Use a confirmed unaffected baseline date no later than the offer. Discounts are permitted. Positive `unaffected_price`. Nonnegative `offer_price`. C7 repair eligible.

### 56 · Volume-weighted average price (VWAP) · `vwap`

Aggregate trading value per share across disjoint trading intervals.

- **Formula** `sum(bucket_vwap*trade_volume)/sum(trade_volume)` → `per_share`
- **Inputs** prices [bucket_vwap, per_share] and volumes [trade_volume, count], historical flows by class
- **Method and limits** `ordered_buckets` · Paired prices and volumes schedules by interval, with bucket_vwap and trade_volume concepts. Confirm coverage, positive volume and corporate action adjustments. No close-price proxy. Complete policy required. C7 repair eligible.

### 57 · Acquisition premium to VWAP · `premium_to_vwap`

Offer relative to target VWAP through the baseline date.

- **Formula** `(offer_price-vwap)/vwap` → `ratio`
- **Inputs** `offer_price` [per_share, instant, target, class], `vwap` [per_share, flow, target, historical, class]
- **Method and limits** `standard` · Match target class. Require baseline at the window end no later than the offer. Positive `vwap`. Nonnegative `offer_price`. C7 repair eligible.

### 58 · Equity purchase price · `equity_purchase_price`

Gross offer consideration for the acquired block.

- **Formula** `offer_price*shares_acquired` → `money`
- **Inputs** `offer_price` [per_share, instant, target, class], `shares_acquired` [count, instant, target, class]
- **Method and limits** `acquired_block` · Uniform offer and shares actually purchased. Partial purchases do not imply full equity value. Positive `shares_acquired`. Nonnegative `offer_price`. C7 repair eligible.

### 59 · Transaction enterprise value · `transaction_ev`

Enterprise value implied by a full-company offer.

- **Formula** `offer_price*fully_diluted_shares+total_debt+debt_like_items-cash-cash_like_items+preferred_equity+nci` → `money`
- **Inputs** `offer_price` [per_share, instant, target, class], `fully_diluted_shares` [count, instant, target, class], `total_debt` [money, instant, target], `debt_like_items` [money, instant, target], `cash` [money, instant, target], `cash_like_items` [money, instant, target], `preferred_equity` [money, instant, target], `nci` [money, instant, target]
- **Method and limits** `full_diluted_bridge` · 100% diluted offer. Confirm non-overlapping balances and explicit zeros. No acquired-block price. Positive `fully_diluted_shares`. Complete policy required. C7 repair eligible.

### 60 · Exchange ratio · `exchange_ratio`

Buyer shares per target share for fixed dollar stock value.

- **Formula** `stock_value_per_target_share/buyer_share_price` → `ratio`
- **Inputs** `stock_value_per_target_share` [per_share, instant, target, class], `buyer_share_price` [per_share, instant, buyer, class]
- **Method and limits** `fixed_value` · Same-date floating ratio tagged with the buyer share class. Exclude collars. For a fixed ratio bind the contract directly in 64. Positive `buyer_share_price`, `stock_value_per_target_share`. C7 repair eligible.

### 61 · Stock consideration · `stock_consideration`

Value of buyer shares delivered to target holders.

- **Formula** `new_shares_issued*buyer_share_price` → `money`
- **Inputs** `new_shares_issued` [count, instant, buyer, class], `buyer_share_price` [per_share, instant, buyer, class]
- **Method and limits** `issued_shares` · Use the agreed measurement date. Exclude financing shares and cash in lieu. C7 repair eligible.

### 62 · Cash consideration · `cash_consideration`

Cash component for participating target shares.

- **Formula** `cash_per_target_share*shares_acquired` → `money`
- **Inputs** `cash_per_target_share` [per_share, instant, target, class], `shares_acquired` [count, instant, target, class]
- **Method and limits** `standard` · Uniform cash component. No holder elections, earnouts or fees. C7 repair eligible.

### 63 · Total mixed consideration · `mixed_consideration`

Total stock and cash transferred for the acquired block.

- **Formula** `stock_consideration+cash_consideration` → `money`
- **Inputs** `stock_consideration` [money, instant, buyer], `cash_consideration` [money, instant, target]
- **Method and limits** `cash_plus_stock` · Same close and block. Exclude assumed debt and contingent payments. The verified buyer or target may own the result. For another participant, supply a role-to-entity mapping on the calculation policy or report task, e.g. `"output_participants": {"combined": "NewCo", "merger_subsidiary": "MergerSub"}`. The policy cannot override evidenced parties. An unknown participant requires review. A conflicting identity for a known role fails. C7 repair eligible.

### 64 · New shares issued · `new_shares_issued`

Buyer shares delivered under the exchange terms.

- **Formula** `shares_acquired*exchange_ratio` → `count`
- **Inputs** `shares_acquired` [count, instant, target, class], `exchange_ratio` [ratio, instant, buyer, class]
- **Method and limits** `settled_ratio` · Use fixed contractual or settled floating ratio for stock-eligible shares. Exclude fractional settlement. Positive `shares_acquired`, `exchange_ratio`. C7 repair eligible.

### 65 · Pro forma ownership percentage · `pro_forma_ownership`

Post-close common ownership of target sellers.

- **Formula** `new_shares_issued/(buyer_pre_deal_shares+new_shares_issued)` → `ratio`
- **Inputs** `new_shares_issued` [count, instant, buyer, class], `buyer_pre_deal_shares` [count, instant, buyer, class]
- **Method and limits** `seller_stake` · One class at closing. No other issuance, cancellations or prior cross-holdings. Positive `buyer_pre_deal_shares`. Nonnegative `new_shares_issued`. C7 repair eligible.

### 66 · Fully diluted shares outstanding · `fully_diluted_shares`

Basic outstanding shares plus net incremental shares.

- **Formula** `basic_shares + sum(incremental_shares)` → `count`
- **Inputs** `basic_shares` [count, instant, target, class], incremental_shares [count, instant, target, class]
- **Method and limits** `net_incremental` · Complete incremental_shares schedule of named net dilution components. Review exercise proceeds and conversions separately. No weighted-average EPS denominator. Positive `basic_shares`. Complete policy required. C7 repair eligible.

### 67 · Percentage stake acquired · `stake_acquired`

Acquired share count as a fraction of outstanding common shares.

- **Formula** `shares_acquired/basic_shares` → `ratio`
- **Inputs** `shares_acquired` [count, instant, target, class], `basic_shares` [count, instant, target, class]
- **Method and limits** `basic` · One class, existing shares only. No voting-right adjustments or primary issuance. Positive `basic_shares`. Nonnegative `shares_acquired`. C7 repair eligible.

## G · Closing adjustments and financing

### 68 · Net working capital adjustment · `nwc_adjustment`

Seller price adjustment for excess or deficient working capital.

- **Formula** `closing_nwc-nwc_peg` → `money`
- **Inputs** `closing_nwc` [money, instant, target], `nwc_peg` [money, instant, target]
- **Method and limits** `actual_less_peg` · Same closing perimeter and contractual exclusions. Dollar-for-dollar with no collar. C7 repair eligible.

### 69 · Net debt adjustment · `net_debt_adjustment`

Seller price reduction for net debt above the agreed reference.

- **Formula** `reference_net_debt-closing_net_debt` → `money`
- **Inputs** `reference_net_debt` [money, instant, target], `closing_net_debt` [money, instant, target]
- **Method and limits** `reference_less_actual` · Same closing perimeter and debt-like definitions. Net cash is valid. No collar. C7 repair eligible.

### 70 · Final closing purchase price · `closing_purchase_price`

Final amount paid to seller after signed true-ups.

- **Formula** `base_purchase_price+nwc_adjustment+net_debt_adjustment` → `money`
- **Inputs** `base_purchase_price` [money, instant, target], `nwc_adjustment` [money, instant, target], `net_debt_adjustment` [money, instant, target]
- **Method and limits** `two_true_ups` · Confirm only these two adjustments apply and neither is embedded in base. No contingent payments. Complete policy required. C7 repair eligible.

### 71 · Total sources of funds · `total_sources`

Gross financing available at close.

- **Formula** `sum(sources)` → `money`
- **Inputs** sources [money, instant, combined]
- **Method and limits** `gross` · Complete sources schedule of nonnegative named funding amounts. No subtotals. Complete policy required. C7 repair eligible.

### 72 · Total uses of funds · `total_uses`

Gross funding required at close.

- **Formula** `sum(uses)` → `money`
- **Inputs** uses [money, instant, combined]
- **Method and limits** `gross` · Complete uses schedule of nonnegative named applications. No subtotals. Complete policy required. C7 repair eligible.

### 73 · Sources and uses balance · `sources_uses_balance`

Residual funds after all uses at closing.

- **Formula** `total_sources-total_uses` → `money`
- **Inputs** `total_sources` [money, instant, combined], `total_uses` [money, instant, combined]
- **Method and limits** `zero_residual` · A balanced close requires exact zero before display rounding. No automatic balancing plug. Nonnegative `total_sources`, `total_uses`. C7 repair disabled.

### 74 · Incremental interest expense · `incremental_interest_expense`

Full-year pretax interest from a single incremental borrowing.

- **Formula** `incremental_debt*annual_interest_rate` → `money`
- **Inputs** `incremental_debt` [money, instant, combined], `annual_interest_rate` [ratio, flow, combined]
- **Method and limits** `simple_full_year` · Opening principal times annual rate over the next full year. Constant balance. No fees or refinancing savings. Nonnegative `incremental_debt`. C7 repair eligible.

### 75 · Pro forma net debt · `pro_forma_net_debt`

Combined debt less available cash after financing and closing cash movements.

- **Formula** `buyer_net_debt+target_net_debt+debt_issued-debt_repaid-change_in_cash` → `money`
- **Inputs** `buyer_net_debt` [money, instant, concept=net_debt, buyer], `target_net_debt` [money, instant, concept=net_debt, target], `debt_issued` [money, instant, combined], `debt_repaid` [money, instant, combined], `change_in_cash` [money, instant, combined]
- **Method and limits** `closing_bridge` · Full consolidation. Signed change_in_cash is closing cash minus pooled pre-close cash, including financing. Use same-date closing bridge amounts. No separate purchase-price deduction. Nonnegative `debt_issued`, `debt_repaid`. Complete policy required. C7 repair eligible.

### 76 · Pro forma leverage · `pro_forma_leverage`

Post-deal net debt relative to combined annual EBITDA.

- **Formula** `pro_forma_net_debt/pro_forma_ebitda` → `multiple`
- **Inputs** `pro_forma_net_debt` [money, instant, combined], `pro_forma_ebitda` [money, flow, combined]
- **Method and limits** `net_debt_ebitda` · Match year end to debt date. Positive annual EBITDA. Negative net debt is permitted. No covenant add-backs. Positive `pro_forma_ebitda`. C7 repair eligible.

## H · Synergies and pro forma financial analysis

### 77 · Revenue Synergies · `revenue_synergies`

Projected annual revenue benefit after ramp-up.

- **Formula** `revenue_run_rate*realization_fraction` → `money`
- **Inputs** `revenue_run_rate` [money, flow, combined, forecast, pre], `realization_fraction` [ratio, flow, combined, assumption]
- **Method and limits** `annual_realized` · Nonnegative annual run rate times the in-year capture fraction. Exclude one-time costs and items already in standalone forecasts. Nonnegative `revenue_run_rate`. Within [0, 1] `realization_fraction`. C7 repair eligible.

### 78 · Cost Synergies · `cost_synergies`

Projected annual cost benefit after ramp-up.

- **Formula** `cost_savings_run_rate*realization_fraction` → `money`
- **Inputs** `cost_savings_run_rate` [money, flow, combined, forecast, pre], `realization_fraction` [ratio, flow, combined, assumption]
- **Method and limits** `annual_realized` · Nonnegative annual run rate times the in-year capture fraction. Exclude one-time costs and items already in standalone forecasts. Nonnegative `cost_savings_run_rate`. Within [0, 1] `realization_fraction`. C7 repair eligible.

### 79 · After-Tax Synergies · `after_tax_synergies`

Incremental operating income after tax, before integration expenses.

- **Formula** `(revenue_synergies*incremental_ebit_margin+cost_synergies)*(1-tax_rate)` → `money`
- **Inputs** `revenue_synergies` [money, flow, combined, forecast, pre], `incremental_ebit_margin` [ratio, flow, combined, assumption], `cost_synergies` [money, flow, combined, forecast, pre], `tax_rate` [ratio, flow, combined, assumption]
- **Method and limits** `operating_profit` · Full year. Use EBIT contribution on incremental sales and separate savings. One tax rate with full tax capacity. No change in standalone depreciation from savings. Nonnegative `revenue_synergies`, `cost_synergies`. Within [0, 1] `tax_rate`. C7 repair eligible.

### 80 · Present Value of Synergies · `pv_synergies`

Present value of incremental unlevered cash flows before integration costs.

- **Formula** `sum((benefits[t]-reinvestment[t])/(1+wacc)^t)` → `money`
- **Inputs** `wacc` [ratio, instant, combined, assumption, post, firm], benefits [after_tax_synergies, post] and reinvestment [synergy_net_reinvestment], paired forecast money flows, firm, combined
- **Method and limits** `year_end_fcff` · Matched benefits and reinvestment schedules of 1–64 consecutive years from valuation_date. Subtract incremental capex less D&A plus operating NWC investment. Year-end cash flows, flat WACC above −100%, no residual value. Complete policy required. Match nominal or real basis. C7 repair disabled.

### 81 · Total Integration Costs · `integration_costs`

Total expensed, one-time pre-tax integration charges in a forecast year.

- **Formula** `sum(costs)` → `money`
- **Inputs** costs [integration_cost, money, flow, forecast, combined, pre]
- **Method and limits** `annual_expensed` · Ordered costs schedule with distinct nonnegative charges. Exclude capitalized outlays and recurring costs. Complete policy required. C7 repair disabled.

### 82 · Pro Forma Revenue · `pro_forma_revenue`

Combined annual sales after consolidation adjustments.

- **Formula** `buyer_revenue+target_revenue+revenue_synergies-intercompany_sales+purchase_revenue_adjustment` → `money`
- **Inputs** `buyer_revenue` [money, flow, concept=revenue, buyer, forecast, pre], `target_revenue` [money, flow, concept=revenue, target, forecast, pre], `revenue_synergies` [money, flow, combined, forecast, pre], `intercompany_sales` [money, flow, combined, forecast, pre], `purchase_revenue_adjustment` [money, flow, combined, forecast, pre]
- **Method and limits** `full_year` · Full acquisition for the year. Eliminate internal sales once and use a signed purchase accounting adjustment. Nonnegative `intercompany_sales`, `revenue_synergies`. Complete policy required. C7 repair disabled.

### 83 · Pro Forma EBITDA · `pro_forma_ebitda`

Combined annual EBITDA after one-time integration charges.

- **Formula** `buyer_ebitda+target_ebitda+revenue_synergies*incremental_ebitda_margin+cost_synergies-integration_costs+purchase_ebitda_adjustment+elimination_ebitda_adjustment` → `money`
- **Inputs** `buyer_ebitda` [money, flow, concept=ebitda, buyer, forecast, pre], `target_ebitda` [money, flow, concept=ebitda, target, forecast, pre], `revenue_synergies` [money, flow, combined, forecast, pre], `incremental_ebitda_margin` [ratio, flow, combined, assumption], `cost_synergies` [money, flow, combined, forecast, pre], `integration_costs` [money, flow, combined, forecast, pre], `purchase_ebitda_adjustment` [money, flow, combined, forecast, pre], `elimination_ebitda_adjustment` [money, flow, combined, forecast, pre]
- **Method and limits** `full_year_unadjusted` · Full acquisition. Apply incremental EBITDA margin only to new sales. Signed purchase and elimination effects exclude D&A. No normalization of integration charges. Nonnegative `cost_synergies`, `revenue_synergies`, `integration_costs`. Complete policy required. C7 repair disabled.

### 84 · Pro Forma Net Income · `pro_forma_net_income`

Combined annual earnings attributable to common shareholders.

- **Formula** `buyer_common_net_income+target_common_net_income+after_tax_synergies-(integration_costs+incremental_interest_expense)*(1-tax_rate)+purchase_income_adjustment+other_financing_adjustment+elimination_income_adjustment` → `money`
- **Inputs** `buyer_common_net_income` [money, flow, concept=common_net_income, buyer, forecast, post], `target_common_net_income` [money, flow, concept=common_net_income, target, forecast, post], `after_tax_synergies` [money, flow, combined, forecast, post, firm], `integration_costs` [money, flow, combined, forecast, pre], `incremental_interest_expense` [money, flow, combined, forecast, pre], `tax_rate` [ratio, flow, combined, assumption], `purchase_income_adjustment` [money, flow, combined, forecast, post], `other_financing_adjustment` [money, flow, combined, forecast, post], `elimination_income_adjustment` [money, flow, combined, forecast, post]
- **Method and limits** `full_year_common` · Full acquisition. Tax-effect deductible costs and new interest once. Signed after-tax adjustments include purchase D&A, other financing effects such as avoided target interest, and eliminations. Nonnegative `integration_costs`. Within [0, 1] `tax_rate`. Complete policy required. C7 repair disabled.

### 85 · Pro Forma EPS · `pro_forma_eps`

Annual diluted common earnings per weighted-average combined share.

- **Formula** `(pro_forma_net_income+dilution_income_adjustment)/pro_forma_diluted_shares` → `per_share`
- **Inputs** `pro_forma_net_income` [money, flow, combined, forecast, post], `dilution_income_adjustment` [money, flow, combined, forecast, post], `pro_forma_diluted_shares` [count, flow, combined, forecast, class]
- **Method and limits** `annual_diluted` · One class. Include issuance and dilutive instruments in the weighted count. Use a matched signed after-tax numerator adjustment. Dilution eligibility requires review. Positive `pro_forma_diluted_shares`. C7 repair eligible.

### 86 · EPS Accretion/Dilution · `eps_accretion_dilution`

Relative change in annual buyer diluted EPS after the deal.

- **Formula** `(pro_forma_eps-buyer_eps)/buyer_eps` → `ratio`
- **Inputs** `pro_forma_eps` [per_share, flow, combined, forecast, class, post], `buyer_eps` [per_share, flow, concept=diluted_eps, buyer, forecast, class, post]
- **Method and limits** `annual_diluted` · Same share class and positive standalone buyer EPS. No exchange-rate conversion. Positive `buyer_eps`. C7 repair eligible.

### 87 · Acquisition Net Value Creation · `acquisition_net_value`

Buyer surplus after the premium to standalone enterprise value and deal costs.

- **Formula** `standalone_ev+pv_synergies-transaction_ev-pv_integration_costs-pv_transaction_costs` → `money`
- **Inputs** `standalone_ev` [money, instant, concept=enterprise_value, target, firm], `transaction_ev` [money, instant, target, firm], `pv_synergies` [money, instant, combined, post, firm], `pv_integration_costs` [money, instant, combined, post], `pv_transaction_costs` [money, instant, buyer, post]
- **Method and limits** `buyer_surplus` · Full acquisition at valuation_date. Match EV bridges and price basis. After-tax costs must be absent from both synergy PV and transaction EV. Nonnegative `pv_integration_costs`, `pv_transaction_costs`. Complete policy required. Match nominal or real basis. C7 repair disabled.

## I · Investment returns and discounted cash flow

### 88 · Weighted Average Cost of Capital · `wacc`

Market-weighted required return on debt and common equity after the tax shield.

- **Formula** `(market_equity*cost_of_equity+market_debt*after_tax_cost_of_debt)/(market_equity+market_debt)` → `ratio`
- **Inputs** `market_equity` [money, instant], `cost_of_equity` [ratio, instant, equity], `market_debt` [money, instant], `after_tax_cost_of_debt` [ratio, instant, post]
- **Method and limits** `market_values` · Same valuation_date, nonnegative market weights and positive total capital. No preferred tranche or second tax shield. Nonnegative `market_equity`, `market_debt`. C7 repair eligible.

### 89 · Cost of Equity (CAPM) · `cost_of_equity`

Risk-free return plus compensation for systematic risk.

- **Formula** `risk_free_rate+levered_beta*equity_risk_premium` → `ratio`
- **Inputs** `risk_free_rate` [ratio, instant], `levered_beta` [ratio, instant], `equity_risk_premium` [ratio, instant, assumption]
- **Method and limits** `capm` · At valuation_date. Levered beta is dimensionless. Match horizon and currency externally. No additional premia. C7 repair eligible.

### 90 · After-Tax Cost of Debt · `after_tax_cost_of_debt`

Borrowing cost net of the marginal tax shield.

- **Formula** `pretax_cost_of_debt*(1-marginal_tax_rate)` → `ratio`
- **Inputs** `pretax_cost_of_debt` [ratio, instant, pre], `marginal_tax_rate` [ratio, instant]
- **Method and limits** `full_tax_shield` · At valuation_date. Full immediate interest deductibility only. Within [0, 1] `marginal_tax_rate`. C7 repair eligible.

### 91 · Present Value · `pv`

Value today of one or more future firm cash flows.

- **Formula** `sum(fcff[t]/(1+wacc)^t)` → `money`
- **Inputs** `wacc` [ratio, instant, assumption, post, firm], flows [fcff, money, forecast, firm, post]
- **Method and limits** `year_end_fcff` · Contiguous annual forecast FCFF from valuation_date, flat after-tax WACC, end-year timing. No time-zero flow or residual. Complete policy required. Match nominal or real basis. C7 repair disabled.

### 92 · Net Present Value · `npv`

Project value net of initial investment.

- **Formula** `sum(fcff[t]/(1+wacc)^t)-initial_outlay` → `money`
- **Inputs** `wacc` [ratio, instant, assumption, post, firm], `initial_outlay` [money, instant, firm], flows [fcff, money, forecast, firm, post]
- **Method and limits** `year_end_fcff` · Contiguous annual forecast FCFF from valuation_date, flat after-tax WACC, end-year timing. Positive outlay magnitude. Include disposal proceeds in flows if applicable. Nonnegative `initial_outlay`. Complete policy required. Match nominal or real basis. C7 repair disabled.

### 93 · Terminal Value — Perpetual Growth · `terminal_growth`

Continuing operating value at the final explicit year end.

- **Formula** `terminal_fcff*(1+perpetual_growth)/(wacc-perpetual_growth)` → `money` as `terminal_value`
- **Inputs** `terminal_fcff` [money, flow, concept=fcff, forecast, post, firm], `perpetual_growth` [ratio, instant, assumption], `wacc` [ratio, instant, assumption, post, firm]
- **Method and limits** `last_year_fcff` · Positive final-year FCFF. Grow once. Growth above −100% and below WACC. Both assumptions dated valuation_date. Positive `terminal_fcff`. Match nominal or real basis. C7 repair disabled.

### 94 · Terminal Value — Exit Multiple · `terminal_multiple`

End-of-horizon enterprise value from annual exit EBITDA.

- **Formula** `terminal_ebitda*exit_ev_ebitda` → `money` as `terminal_value`
- **Inputs** `terminal_ebitda` [money, flow, concept=ebitda, forecast], `exit_ev_ebitda` [multiple, instant, assumption]
- **Method and limits** `exit_ebitda` · Positive final-year unadjusted EBITDA and trailing exit EV/EBITDA selected at valuation_date. No forward-year substitution. Positive `terminal_ebitda`, `exit_ev_ebitda`. C7 repair disabled.

### 95 · DCF Implied Enterprise Value · `dcf_ev`

Present operating value including continuing value.

- **Formula** `sum(fcff[t]/(1+wacc)^t)+terminal_value/(1+wacc)^n` → `money` as `enterprise_value`
- **Inputs** `wacc` [ratio, instant, assumption, post, firm], `terminal_value` [money, instant, forecast, firm], flows [fcff, money, forecast, firm, post]
- **Method and limits** `year_end_fcff` · Contiguous annual forecast FCFF from valuation_date, flat after-tax WACC, end-year timing. Terminal value at last flow date covers subsequent flows only. Exclude non-operating assets. Complete policy required. Match nominal or real basis. C7 repair disabled.

### 96 · Internal Rate of Return · `irr`

Annual return that makes equity NPV zero.

- **Formula** `solve(sum(flows[t]/(1+irr)^t)=initial_outlay)` → `ratio`
- **Inputs** `initial_outlay` [money, instant, equity], flows [net_equity_cash_flow, money, equity, post]
- **Method and limits** `conventional_annual` · Positive initial outlay at valuation_date. Annual nonnegative net equity receipts with at least one inflow. No irregular dates or multiple sign changes. Positive `initial_outlay`. Complete policy required. C7 repair disabled.

### 97 · Multiple on Invested Capital · `moic`

Total investor value relative to paid-in capital.

- **Formula** `(distributions+residual_equity_value)/invested_capital` → `multiple`
- **Inputs** `distributions` [money, instant], `residual_equity_value` [money, instant], `invested_capital` [money, instant]
- **Method and limits** `total_value` · Cumulative distributions and paid-in amounts as of valuation_date. Residual excludes distributed cash. No time weighting. Positive `invested_capital`. Nonnegative `distributions`, `residual_equity_value`. C7 repair eligible.

### 98 · Payback Period · `payback_period`

Elapsed time until cumulative receipts cover the investment.

- **Formula** `first_recovery_years(initial_outlay,flows)` → `years`
- **Inputs** `initial_outlay` [money, instant, equity], flows [net_equity_cash_flow, money, equity, post]
- **Method and limits** `linear_in_year` · Positive initial outlay at valuation_date and annual nonnegative equity receipts. Uniform intra-year recovery. No discounting or extrapolation. Positive `initial_outlay`. Complete policy required. C7 repair disabled.

## Methodology references

These references motivate the conventions. Individual contracts, accounting policies, and analyst decisions still require separate review.

- The [SEC non-GAAP guidance](https://www.sec.gov/divisions/corpfin/faqs/nongaapfaq.htm) explains the earnings basis of EBIT and EBITDA and distinguishes other adjusted measures.
- The CFA Institute readings on [free cash flow valuation](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/free-cash-flow-valuation) and [cost of capital](https://www.cfainstitute.org/insights/professional-learning/refresher-readings/2026/cost-capital-advanced-topics) describe firm versus equity cash flows, market weights and the debt tax shield.
- NYU Stern covers [terminal value](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/valquestions/termvalapproaches.htm) and [IRR ambiguity](https://pages.stern.nyu.edu/~adamodar/pdfiles/acf2E/Chap5.pdf).
- A [filed merger agreement](https://www.sec.gov/Archives/edgar/data/1492426/000119312517185543/d377168dex24.htm) illustrates signed working-capital, debt and cash adjustments. The registry does not generalize that contract to every transaction.

## Extending the registry

Add a numbered `Spec` with an explicit `category` to the relevant category module and define role descriptors, an expression, domain and period rules. Use `expand` and `expression` for variable-length inputs. A bespoke `compute` callback receives normalized fractions in definition order and must raise `Issue` for unsupported cases. Such callbacks are outside C5. Keep the reference and schema synchronized. Existing category modules register automatically through their `SPECS` lists.
