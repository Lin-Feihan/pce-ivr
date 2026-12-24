# Verification reference

## Workflow

For one atomic claim, the controller expands the requested profiles once. It serializes the current claim, wraps it in ModelOutputThunk and runs one custom Mellea Requirement per rule and target with a fresh ChatContext per validation pass. The callback reads curated evidence from the request. The adapter checks the payload, boolean and feedback. DummyBackend requires no generation. The separate SDK regression test verifies that ChatContext carries evidence and SimpleContext omits it.

## Rule registry and dependencies

| Checks | Implemented boundary |
| --- | --- |
| F3, F5 | Canonical entity IDs, explicit aliases and roles, period kind and dates. A mismatch with uncertain attribution stays unresolved. |
| F6 | Compatible units, scales and dimensions. A confirmed same-digit scale relabeling can fail here. Missing FX support stays unresolved. |
| F2 | Requires F3, F5 and F6. Compare signed values and direction only with compatible curated concepts and scopes, independent reviewed evidence and adequate precision. |
| C2 | Requires F2 and T4.1. Check role bindings, input availability, exact values and the unaffected price date. |
| C4 | Check canonical observed formulas and selected explicit errors. Missing or unrecognized expressions remain unresolved. |
| C6 | Check dimensions, entity, currency, scope and formula-specific dates. |
| C7 | Requires C2 and C6. Recalculate with the selected reference definition even if C4 is unresolved. |
| C7.1 | Requires C4. Checks arithmetic on reported inputs independently of input suitability. |
| T1.1–T1.4 | Citation coverage, optional recorded access, document identity and literal quote offset. Access or matching text alone cannot establish support. |
| T3.1–T3.2 | Requested version, supplied supersession order and mixing of versions within a document. |
| T4.1 | Bind each calculation input to a source field and compare used, available and specified versions. |
| T5.1–T5.2 | Compare timezone-aware public availability with the inclusive cutoff and check allowed source classes. |

In the default baseline, F1 (semantic support), F4 (accounting definitions), F7 (reporting scope), C1 (financial logic), C3 (assumptions), C5 (code), T2 (research steps) and T6 (approvals) are reserved. Matching a curated field does not establish those broader checks.

## Status and certification profiles

The request determines scope before evaluation. The numerical profile in the premium example requires C7. The Phase 1 calculation profile also requires C4. The latter covers only the listed rules and prerequisites. Profile names are labels, not built-in policies.

Completed checks record PASS, FAIL or UNRESOLVED. A native false can mean either FAIL or UNRESOLVED. Other statuses carry no financial verdict. N/A excludes an inapplicable check. NOT_EVALUATED marks deferred work. BLOCKED carries upstream root references. SYSTEM_ERROR records an execution exception.

Any required failure gives REJECTED. Otherwise, missing execution, errors or no completed applicable requirement give SUSPENDED. Insufficient evidence gives UNRESOLVED. Remaining blocks prevent certification. Only a complete set of applicable passes gives CERTIFIED. Optional checks remain visible. Inspect uncovered targets even on rejection.

## Deterministic repair and re-validation

A rejected profile can trigger a new structured version. Permitted edits are verified numeric or direction corrections, confirmed scale changes, finite recalculated results and unambiguous quote offsets within a verified document. Trace problems can prevent repair. A known failed C4 prevents direct C7 correction. The planner does not rewrite formulas, replace entities, invent sources or edit original prose. Every candidate reruns the fixed plan. A previously passing target that stops passing triggers REGRESSION_REVIEW. The controller stops on a system error, lack of safe action or the configured limit. Downstream IDs flag manual review only.

## Verification history and ground truth isolation

Each run stores its UUID, UTC time, software versions, original request, rule versions, targets, evidence IDs, extraction and decision methods, reasons, per-profile decisions, repair candidates, affected IDs, counters and stop reason. Compare histories by case ID after excluding run_id and timestamp. Legacy local histories may include the full Python build string. Retain the interpreter version when comparing those runs.

The CLI has no label argument. Runtime models reject extra fields. Keep labels and independent reviews outside the input directory. Inspect free text manually for accidental answer leakage. Recorded histories include the full request, so never publish private runs. Tracked histories cover two baseline cases and one [scripted semantic review](review.md).

## Claim and evidence schema



Copy examples/sign.json or examples/premium.json. Use one file per atomic claim. templates/claim.json is the claim fragment and templates/evidence.json is one member of the evidence map. templates/request.schema.json describes the complete request. Keep templates/ground_truth.json separately in an evaluator-only directory for experiments. Never paste labels into the request. The runtime reads only named case files. samples.py regenerates bundled synthetic fixtures and templates, so work in separate files.

- Supply case_id, synthetic, level, claim, evidence and profiles. Preserve the exact original text, including signs. Use unique IDs per report. Store dates as YYYY-MM-DD and timestamps with offsets. The cutoff is inclusive. Naive timestamps cannot establish availability. Supply allowed_sources as permitted source classes.
- Bind each fact ID to one adjudicated reference via evidence and field. Split conflicting evidence for manual review. Cite any number of documents. The offset is a zero-based Python character index into evidence.text. Use exact quotes. Document IDs and versions come from original files. versions maps document IDs to required versions. used_version identifies an input snapshot. The optional HTTP rule reads recorded status only.
- Record the source path or URL, extraction method, reviewer identifier, independence and attribution_confirmed. Set attribution_confirmed only with evidence that this specific datum is being attributed to the reported subject/period. Without this link, a mismatched period alone is inconclusive. Concept, scope, role, dates and alias mappings are curated inputs. The baseline performs no NLP, fiscal calendar inference or independent F4/F7 assessment. Level 2 can carry text but needs externally extracted fields for numeric checks.
- Enter numeric strings without currency or percent symbols. Use signed changes, parentheses for negatives, and direction as a consistency check. Units: money, per_share, count, ratio, percent, pp, bps, multiple. Money and per_share require currency. Use scale one, thousand, million or billion for money/count. No FX inference. Scale mismatch diagnosis is limited to explicit same-digit relabeling. Store disclosed_places for a rounded source. Exact rational arithmetic is the default. Example policy: {"precision":{"premium":{"mode":"half_up","places":2},"revenue":{"mode":"half_even","places":0,"allow_approx":true}}}. Places refer to reported units. No global epsilon. An exact non-terminating value needs an explicit rounding policy before repair.
- Specify profiles before running. required and optional contain rule IDs. T1/T3/T4/T5 expand to children. C7 means reference result, C7.1 observed arithmetic. C7 requires C2/C6, C2 requires F2 and T4.1, F2 requires F3/F5/F6. C7.1 requires C4. Dependencies are mandatory and apply to the entire atomic bundle. Include only relevant facts. Include T5 explicitly when cutoff compliance is part of certification. Request T1 and set require_links for mandatory citations. check_http defaults to false. Version mixing within one document is excluded unless allow_mixed_versions is set. Include unimplemented checks to suspend a broader profile when appropriate.
- Use max_repairs=0 for an unrepaired baseline. Two is the hard maximum. Each changed version reruns the fixed plan. Read attempts[0] even when final is certified. The repair planner edits fields, not text. Review affected claims manually. A regression causes a stop. Repair evaluation remains PENDING. Invalid request schemas fail before certification. Exceptions inside individual checks become SYSTEM_ERROR. No automatic backend retries.

## Formula registry and current limitations

Choose a confirmed definition_source. The observed field is a normalized transcription of the original formula using the role names below. Keep it null if unseen. C4 recognizes canonical forms (whitespace ignored) and a small set of wrong denominators or inversions. Other expressions remain unresolved. Preserve the raw derivation in the original text or evidence.

| ID | Canonical form | Restricted basis |
|---|---|---|
| premium | (offer_price-unaffected_price)/unaffected_price | Same currency per share, specified unaffected baseline date |
| growth | (current_revenue-prior_revenue)/prior_revenue | Both concepts revenue, ordered non-overlapping periods, equal duration and kind |
| net_margin | net_income/revenue | Same period, same scope |
| ev_ebitda | enterprise_value/ebitda | Point EV at period end, same scope |
| to_ev | equity_value plus signed adjustments | Same date, complete curated bridge |
| to_equity | enterprise_value plus signed adjustments | Same date, complete curated bridge |

Use roles as input keys and fact IDs as values. Except growth, concepts match role keys. For bridges, adjustments maps explicitly required component names to +1 or -1 in the chosen direction. Set adjustments_complete only after review. Canonical observed forms append signed names in sorted order, e.g. equity_value-cash+debt. No default debt, cash or other adjustment. Nonpositive denominators and uncertain periods require review. C7 uses exact verified values. C7.1 checks arithmetic in the observed recognized formula even if an input date is unsuitable.



## Optional XBRL checks

The [filing pilot](../examples/xbrl/README.md) uses a separate registry. The engine expands dependencies against that registry and sends each applicable rule and target through Mellea. The default registry stays unchanged.

- [Shared policy](../policies/xbrl.json) binds revenue and net income to US-GAAP names, pins FASB resources and defines the versioned product axis. [Filing configuration](../examples/xbrl/registry.json) selects dates, taxonomy version, reviewed aliases, members and scope containment for each disclosure.
- F4 resolves exact registered concepts. F7 compares complete dimension sets against reviewed scopes. A known concept mismatch or a documented subset/superset mismatch fails only with confirmed attribution. Unknown definitions, unmatched scope and comparison-only mismatches remain unresolved.
- F2, C2 and C6 retain F4/F7 blockers for affected inputs. The repair planner stops on any unresolved or failed F4/F7 result. The history preserves the resolved policy and selected fact occurrences.

The pilot covers annual USD amounts disclosed in millions. It does not infer new aliases, interpret arbitrary dimensions or validate the full discoverable taxonomy set.
