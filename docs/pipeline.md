# Offline report pilot

From the repository root with baseline dependencies installed, choose a fresh output directory.

```sh
python -m pce.pipeline examples/pipeline --out history/pilot
python -m unittest discover -s tests -p test_pipeline.py -v
python -m unittest discover -s tests -v
```

Run the complete suite with the two data environment variables described in [the XBRL guide](../examples/xbrl/README.md). E5 requires the same filings. The original baseline, XBRL and review commands remain separate.

## Workflow and outputs

The [synthetic premium example](../examples/pipeline/) starts with USD 100, USD 80 and a reported 25% premium. The source supplies USD 90 for the unaffected price. The first pass rejects that input under F2 and blocks C2 and C7. After the price repair, C7 detects the stale premium. The second edit updates it to 11.11%.

The CLI saves original.md, revised.md, verification.json and release_decision.json. The [archived run](../examples/outputs/pipeline/) omits the duplicate original. Compare the three rounds, input versions, edits and final snapshot. Timestamps, run IDs and file line endings can vary. AUTHORIZED here describes a simulated decision only. Independent repair evaluation remains pending.

## Extraction coverage

In both modes the response order in mock.json is Extraction, CoverageReview, then any financial responses. Insert an Extraction patch and a fresh CoverageReview for each repair. An old script with no review now stops before financial verification. A clean scripted review is `{"gaps":[]}`. A finding for a skipped second line can look like this.

```json
{"gaps":[{"block":1,"offset":0,"text":"The board dissented.","claim":null,"missing":"Board dissent","reason":"Skipped as a transition","suggestion":"Add the board's dissent as a separate item."}]}
```

Use exact non-overlapping spans. Put verbatim qualifiers such as `["may", "up to", "subject to regulatory approval"]` in the affected item's `conditions`. Python checks each occurrence against its own span, checks unexplained text between spans and validates review excerpts and offsets. Ambiguous scope, paraphrases and meaning hidden by full-length quotations need semantic review. Scripted responses exercise the protocol only and provide no accuracy estimate.

Patches supply new items or replacements with stable IDs and updated input links. They leave the report and its version unchanged. Set `extraction_rounds` in policy.json to 0, 1 or 2 (default 2). Financial repair has a separate budget. Inspect `extraction_rounds` in verification.json for snapshots, findings, review status and patches, `calls` for raw responses and feedback, and `coverage_gaps` for current findings. Check `coverage_status` even if the list is empty. Missing or invalid review and unresolved gaps require human review. Only a passing extraction feeds routing and F1, which compares claims with external evidence.

For semantic rechecks the reviewer receives the prior gaps indexed by their previous round positions, the earlier extraction, the patch and the current extraction. For each prior semantic gap, include a decision such as `{"gap_index":0,"resolved":true,"field":"analysis","reason":"The revised analysis retains the forecast."}` in `resolutions`. Python verifies that the named field changed at the relevant span. Empty findings alone cannot clear an unconfirmed semantic gap. Newly covered source passages and explicitly restored approval terms can be verified by position.

## Real-report mode

Strict mode remains the default. Use `python -m pce.pipeline examples/pipeline --mode real-report --out history/real` or set `"mode": "real-report"` in policy.json. The CLI option takes precedence. Both modes use the same offline Mellea workflow, financial registry and release checks.

Real-report mode routes each extracted item using its kind, financial fields, references and dependencies. Operator-supplied `templates` contain Task objects. The first matching selector wins in this order: explicit task ID, `formula:premium`, `concept:offer_price`, then `kind:fact` (substitute the applicable names). Global required rules still apply. To work without predetermined IDs, omit `tasks` and move reusable policies into templates. IDs in the extraction still link dependent claims. Explicit task IDs remain mandatory if supplied.

The router can bind a unique cited field by entity (including policy aliases), concept, role, period and scope. It never infers attribution confirmation or the version used from a matching value. Provide reviewed bindings for automatic fact repairs and input lineage. Registered formulas supply their definitions. Method objectives, baseline dates, assumption limits and approval authority still require appropriate policy evidence. Curated fields work without XBRL.

The audit records the plan, executed rules, unverified targets and reasons, and normalized formulas. C4 checks normalized expressions against the registry. The transcription itself still needs review when the report uses prose. Recognized headings, list markers, citations and filing identifiers do not count as amounts. Unmapped numbers, missing fields, suspected skipped assertions, invalid anchors and broken dependency graphs must be resolved before financial checks.

## Repair checkpoints

F1 repairs require a nonempty, verbatim span at its cited offset in the latest judgment. The span may be part of a longer document. Direction edits require an unambiguous verb and matching structured direction. Each edit triggers a fresh report pass. If a later edit regresses or remains unconfirmed, the pipeline restores the most recent synchronized version with verified edits and keeps release blocked. Check `final_version`, `discarded_edits` and `discarded_rounds` alongside the retained history.

## Strict input boundary

- report.md is UTF-8 Markdown or plain text. A block is one physical line, including table rows and footnotes. Quote offsets are zero-based Unicode character offsets. Keep an atomic text span on one line. Unprocessed lines, overlapping anchors, missing task IDs, skipped numeric lines, ambiguous numeric spans and cyclic or missing input links prevent simulated release. This does not prove extraction completeness.
- mock.json contains the ordered generation responses, starting with Extraction. It has no financial verdicts in the premium example. Each semantic assessment, revision and reassessment consumes another scripted response. The adapter supplies the response and a generation log for Mellea 0.9.0. Each fresh session uses instruct with format and grounding_context followed by a schema Requirement and validate. Scripted formatting is checked after generation. No constrained decoder or live inference is tested.
- sources.json maps a structured reference ID to a curated fixture, a path relative to the input folder, an HTTPS URL, or a pinned filing filename. Only trusted operator-provided catalogs are appropriate. HTTPS is disabled unless --https is specified. No redirects, search or access bypass. Use --xbrl DIR for the pinned filing set. Plain text, HTML body and Markdown can carry separately curated metadata. Structured financial fields and their independent provenance still require curation or pinned XBRL. URL availability alone never establishes a fact.
- policy.json contains task requirements, independently supplied bindings, formula definitions, precision, method policies, scenarios, trace evidence and optional report approval requirements. Inspect Policy.model_json_schema() and Extraction.model_json_schema(). The model cannot supply permissions or reduce required checks. Use task.required to require F1 for a numerical statement beyond its structured fields. For other text, F1 runs by default except reported actions, which require T2. External logs supplied in a task are treated as uncorroborated. Empty or inapplicable mandatory checks cannot confer authorization.
- All required rows run through the Mellea requirement adapter in engine.py. The report loop runs one verification pass at a time with inner repairs disabled. Python owns routing, evidence comparison, conflict handling and the repair budget. A rejected candidate or failed synchronization leaves the original report available. Revisions target unique numeric fields or an anchored F1 text span. Set task.rewrite to request a constrained rewrite instead of the default extractive correction. Semantic changes require another F1 call. Language fidelity remains unmeasured.
- Every applied edit increments that claim and report version. Each round rebuilds calculation inputs from current upstream claims. The example uses half-up rounding to two decimal places for the premium. Its three passes cover a blocked calculation, a detected arithmetic discrepancy and a corrected premium. The stored single-pass histories have no internal repair budget. Read verification.json edits and stop for report-level repair history.

## Controls and limits

The CLI requires scripted responses. The operator maps reference IDs to source files and can supply claim-specific tasks. It does not discover links or select financial fields from arbitrary prose automatically.

- extraction.py checks for digits outside located values, linked dates, entity identifiers and citation markers, including gaps inside processed lines. Explicit currency, scale and unit mismatches block release. These conservative checks can flag unrelated numbers. They cannot detect every wording change or missing nonnumeric assertion.
- evidence.py records source retrieval status. routing.py treats every supplied citation as required. A missing source leaves T1.1 unresolved even when another citation is available.
- pipeline.py coordinates full reruns. revision.py proposes edits and checks text anchors. release_policy.py binds simulated decisions to the reviewed snapshot.

## Authorization

All outputs are simulations. delivery_permitted is always false. There is no transport. Inspect release_decision.json for blockers and disclosures before interpreting revised.md. A withheld candidate is not ready for delivery.

To replay a simulated review, pass --authority FILE using Authority.model_json_schema(). Bind each decision to the execution snapshot in claim, the report version in version, the exact disclosure key in item and scope accept_uncertainty. Include a nonempty reason, actor, timestamp and decision. Include the designated advisor list, creation time and review cutoff. If approval_required is true, also supply a complete publish gate bound to the same snapshot and time window. Identity, record integrity and clock trust are simulated. No approval is generated. Changing report text, evidence, policy, extraction, versions or rule outcomes invalidates the old binding. A disclosure acceptance cannot remove a failure or blocked dependency. Records and excerpts may contain confidential material. Keep run directories private.

## Calculation inputs

Each task can supply the [registry policy fields](financial-calculation-registry.md). Map input roles to upstream claim IDs. For a source fact, bind the versioned evidence field on its task. For a calculated input, include a fully annotated result and link the upstream calculation directly. The pipeline checks the upstream report profile, version, exact normalized result, and transitive dependencies in topological order. It records source IDs and input versions in each round. Rounded-only results need review. A dependency that has not passed cannot serve as verified evidence. The pipeline rebuilds proofs after every edit.
