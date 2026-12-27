# Extended offline certification

Run from the repository root with baseline dependencies. Use a fresh history filename.

```sh
python -m pce.review examples/semantic/claim.json examples/semantic/policy.json --mock examples/semantic/mock.json --out history-semantic.json
python -m pce.review examples/finance/claim.json examples/finance/policy.json --constraints policies/finance.json --out history-finance.json
python -m pce.review examples/records/claim.json examples/records/policy.json --out history-records.json
python -m unittest discover -s tests -p test_review.py -v
```

All three examples use synthetic data. The default baseline and optional XBRL commands retain their original registries.

- [Semantic](../examples/semantic/claim.json) uses scripted answers. The [recorded audit](../examples/outputs/semantic.json) shows rejection, an extractive correction and revalidation. Independent evaluation remains pending. Removing --mock leaves F1 unresolved. Run IDs and times vary.
- [Finance](../examples/finance/claim.json) passes C1 and C3 under [illustrative constraints](../policies/finance.json). The 0 to 10 percent scenario range is a test parameter, not a general financial threshold. The separate case policy provides observations, source IDs and reviewed excerpts. Duplicate fields across the two files are rejected. These checks do not certify the premium calculation.
- [Records](../examples/records/claim.json) passes C5. T2 and T6 remain unresolved because the CLI never treats supplied logs as externally corroborated. The tests separately simulate complete trusted records.

## Integration

Use review(context, policy, backend) from pce.review. Parse the two inputs with VerificationContext and Review. Review.model_json_schema() exposes the policy contract. The policy combines researcher-specified constraints and observed inputs for this claim. Keep evaluation labels separate. Select required rules in the context profiles. The review function adds six rules to a private copy of the registry and delegates to the existing Mellea requirement loop. It accepts a custom registry, verifier and planner together for extensions. It does not automatically extract XBRL evidence.

Audit.model_dump_json() includes policy, calls, decisions, versions, review reasons and the simulation flag. Logs include full evidence, code and reviewer identifiers. Keep private runs local. A simulated certificate has no evidentiary force. Re-approval and independent repair evaluation are separate decisions.

## Review boundaries

- F1 receives the exact current claim and the texts of documents referenced by bindings and citations. Backend.generate receives a prompt, JSON payload and output schema. Judgments require a relation, rationale and citations. Support and contradiction require exact quote offsets. Location alone cannot establish meaning. Review requests abstain. Malformed output is a technical error. A text-only repair can select a whole cited evidence excerpt preserving supplied literal anchors. Provide short, complete evidence excerpts and identify essential names and terms. Literal anchors cannot ensure semantic identity. Revalidation uses a fresh claim version. No free-form rewriting or automatic approval is permitted.
- C1 compares the proposed formula with an objective-specific allowlist. Researchers provide both economic bases, the axes requiring equality and optional unique component IDs. C4, C6 and C7 remain independent checks. Include them explicitly when required.
- C3 checks declared status, kind, units, inclusive decimal bounds, allowed sources, cited excerpts and ordered scenario pairs (low <= high). Missing observations remain unresolved. An explicit empty scenario means no assumptions. Deterministic basis checks require a researcher-reviewed span for that assumption. The reviewer supplies the financial relevance and appropriate bounds. Selecting C1 or C3 in semantic requires a further grounded judgment after structured checks. For C3 this replaces prior span approval, while exact grounding and allowed sources remain mandatory. Manual review reasons are recorded without fabricating human decisions.
- C5 supports one arithmetic expression up to 512 characters over canonical role names and small integer constants. See the [registry](financial-calculation-registry.md) for supported methods. It interprets the syntax tree with rational arithmetic on normalized inputs. It never executes submitted Python. A counterexample fails. Passing requires a reference tree match. Unsupported syntax and unproven equivalence remain unresolved. This does not establish which code ran or validate its inputs.
- T2 uses a single successful event per required step and claim version. It checks event identity, tool, timestamps, dependency order and artifact links. Ambiguous successful retries need review. T6 uses a single approval gate with a supplied authority list. The latest in-scope decision at the cutoff controls, including expiry and revocation. Use timezone-aware timestamps. A corrected version needs matching records.
- Missing policy for T2/T6 means unobservable. Empty steps or an empty approval scope mean not required. Missing mandatory submissions fail the documentation check only. Contradictory records can fail internal checks. Consistency alone stays unresolved. Only a trusted caller can designate externally verified feeds via external_records=("T2","T6") and each feed must also be complete. These are trust assumptions, not authentication. Test fixtures simulate them. No records are created by the verifier.

See tests/test_review.py for executable examples of the policy, scenario, event and approval structures.
