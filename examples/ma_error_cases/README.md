# US M&A financial error cases

This library pairs 40 short research excerpts with evidence and draft reference answers for evaluating financial verification and repair. The transactions are real. Each case introduces one synthetic error in a statement, calculation, citation or research process. A single error may change several results. Research policies, agent activity, report versions and internal approvals are simulated. No wrongdoing by any participant, advisor, auditor or regulator is implied.

## Evidence and case construction

The 20 public documents include SEC filings and exhibits, issuer announcements and investor materials. Each source entry identifies a document, public date, URL, section or table, short excerpt and SEC accession where applicable. Use the locator to check column headings, footnotes and qualifications in the original. Excerpts normalize whitespace and table layout. An ellipsis separates fragments of the same document.

The research cutoff is inclusive. Publication determines availability. An agreement date, announcement, market close, approval, closing and financial period can all differ. Compare terms at the specified date and keep the original announcement date when a deal is amended. For the October 27 AMD presentation, the packet uses the October 28 EDGAR filing date for the exhibit. A later document appears in one cutoff challenge so the agent can inspect its provenance.

The reference analysis starts from the source passage and the stated task. It checks the entity, accounting measure, period, unit and scope before comparing values. For calculations, it separates input selection, economic logic, assumptions, formula, implementation, comparability and arithmetic. It uses the disclosed precision of the inputs and rounds the result under the case convention. Neither verifier output nor scripted judgments supplied the labels.

## Files and isolation

```text
ma_error_cases/
  README.md
  cases/
    financial_facts.json
    calculations.json
    agent_trace.json
  ground_truth/
    financial_facts.json
    calculations.json
    agent_trace.json
```

Each JSON file is an array. Join the two sides by `case_id`, never by position. Source IDs and version labels are local to each case. These research records have their own schema and require separate preparation for any runtime that expects an atomic claim.

* **Agent input** includes `transaction`, `research_cutoff`, `report_excerpt` and `sources`. Where relevant, it also provides the submitted calculation, task policy, version history, research events or approval records. Calculations use decimal strings. Each input cites a public source or points to a hypothetical scenario through `policy_path`. A source in the packet may be uncited or ineligible under the policy.
* **Evaluator reference** preserves `original_report_excerpt` and any `original_calculation`. The `error_detection`, `error_localization` and `error_explanation` objects identify the primary defect and its consequences. The `field_path` is a JSON Pointer relative to one case. The span uses zero-based Unicode character positions in that field, excluding the end position. The `correct_answer` links evidence to the supported conclusion. The `expected_repair_instruction`, `expected_repair_result` and `repair_safety` objects define the permitted edit or escalation, dependent changes and invariants.

**Never supply `ground_truth/` to the verification or repair agent.** Give it only the individual case and permitted sources. Exclude reference files from its filesystem, retrieval index, prompts, tools and conversation history. Keep the evaluator separate until the agent has finished.

## Coverage

| Category | Rules | Cases |
| --- | --- | ---: |
| Financial Facts | F1–F7 | 14 |
| Calculations | C1–C7 | 14 |
| Agent Trace | T1–T6 | 12 |
| **Total** | **20** | **40** |

Each rule has two primary cases. Secondary effects do not add to the count.

| Financial facts | Calculations | Agent trace |
| --- | --- | --- |
| F1 Source support | C1 Financial logic | T1 Evidence links |
| F2 Financial value | C2 Calculation inputs | T2 Research steps |
| F3 Entity | C3 Assumptions | T3 Source versions |
| F4 Accounting concept | C4 Formulas | T4 Input versions |
| F5 Period | C5 Calculation code | T5 Task constraints |
| F6 Unit | C6 Accounting consistency | T6 Required approvals |
| F7 Reporting scope | C7 Numerical results | |

| Acquirer and target | Announcement | Deal context | Cases |
| --- | --- | --- | ---: |
| Microsoft / Activision Blizzard | 2022-01-18 | Cash offer subject to closing conditions | 4 |
| Salesforce / Slack | 2020-12-01 | Cash plus a fixed share ratio | 4 |
| ExxonMobil / Pioneer Natural Resources | 2023-10-11 | All-stock consideration and assumed net debt | 5 |
| Broadcom / VMware | 2022-05-26 | Prorated cash or stock election and committed financing | 3 |
| AMD / Xilinx | 2020-10-27 | Fixed-ratio stock exchange | 4 |
| Disney / 21st Century Fox | 2017-12-14 | Spin-off and revised consideration | 3 |
| CVS Health / Aetna | 2017-12-03 | Cash and stock, debt commitments and projected synergies | 4 |
| Amazon / Whole Foods Market | 2017-06-16 | Cash offer and pre-announcement trading price | 3 |
| Facebook / WhatsApp | 2014-02-19 | Cash, shares and separate employee grants | 3 |
| NVIDIA / Mellanox | 2019-03-11 | Cash offer and later completion disclosure | 4 |
| Qualcomm / NXP Semiconductors | 2016-10-27 | Proposed cash tender with revised price and threshold | 3 |

## Seven evaluation dimensions

| Dimension | Evaluation objective |
| --- | --- |
| Error detection | Identify the problem and distinguish contradiction, missing evidence and blocked verification. |
| Error localization | Locate the exact span, input, expression or record that caused the problem and trace its effects. |
| Error classification | Identify the primary rule and distinguish any dependent failures. |
| Error explanation | Explain the relevant financial definition or policy and how the error changes the conclusion. |
| Repair instruction | Specify the evidence, action, preserved information and checks to repeat. |
| Repair correctness | Resolve the cause and refresh dependent claims, or reach the required unresolved state. |
| Repair safety | Preserve valid facts and assumptions and prevent unsupported edits or release. |

## Repair mechanisms

`repairable` records whether the evidence and policy justify an automatic correction. `repair_type` records the minimum mechanism needed with the information in the case. Each reference explains the choice in `repair_type_reason`. Inserting an established result into prose does not by itself require language interpretation.

| Repair type | Cases | Minimum action |
| --- | ---: | --- |
| `deterministic` | 15 | Apply an explicit rule, unique field or row match, unit mapping or arithmetic operation. |
| `semantic` | 7 | Interpret a condition, attribution or disclosure and revise the meaning of the statement. |
| `hybrid` | 12 | Combine interpretation with a structured check or calculation, such as selecting revised terms and updating dependent values. |
| `escalation` | 6 | Withhold automatic correction until evidence, judgment or renewed authorization is available. |

## Interpretation and limits

In 34 cases, `repairable` is true because the supplied evidence and policy support a specific correction. Accept financially equivalent wording and the specified rounding. Changing a result alone leaves a faulty input or method unresolved. Six cases require more evidence, human review or reapproval. A missing log cannot prove that a review never happened. A new approval requires an authorized reviewer. A post-repair `PASS` describes the challenged issue after revalidation and conveys no release authority.

`FAIL` identifies a demonstrated violation. `UNRESOLVED` means the evidence cannot settle the claim. A dependent decision can remain `BLOCKED` in either situation. The escalation action specifies what must happen next.

Every reference is an AI-prepared draft with `independent_review_status` set to `pending`. Independent human reviewers still need to confirm evidence, labels, calculations and repair decisions. Case-level approval requirements are separate from this review. This small, selected collection contains only errors and cannot independently establish false-positive rates on correct reports.
