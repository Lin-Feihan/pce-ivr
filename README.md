# PCE-IVR

PCE-IVR uses [IBM Mellea](https://github.com/generative-computing/mellea)’s **Instruct–Validate–Repair (IVR)** workflow to implement **Proposal–Certification–Execution (PCE)** for financial reports produced by deep research agents.

A research agent can cite the right filing, use the wrong revenue figure, and still calculate a margin correctly. PCE-IVR checks the source, the input, and the calculation separately. When an input changes, the system checks the report again before deciding whether the revised version can be released.

> **Current status** — The claim-driven pipeline parses reports, plans checks, retrieves and maps evidence, runs financial and trace checks, and certifies supported repairs in a fresh report pass. The offline examples run Mellea, Python and Arelle against scripted model responses and pinned sources. The configurable live backend is implemented. End-to-end performance with a live model remains untested. All release decisions are simulated.

[Instruct](#instruct) · [Validate](#validate) · [Repair](#repair) · [Execution](#execution) · [Quick start](#quick-start) · [Future work](#future-work)

## How IVR implements PCE

| PCE stage | IVR operation | Output |
| --- | --- | --- |
| Proposal | **Instruct** extracts claims from an existing report. | Claims linked to report passages, citations, and calculation inputs |
| Proposal | Python plans checks, resolves cited sources, and maps verification inputs. Mellea extracts text candidates when needed. | Source catalog, dependency graph, verification plan, evidence requests, and candidate mappings |
| Certification | **Validate** runs the required checks for each claim. | Evidence, findings, and feedback for each check |
| Certification | **Repair** revises one claim, then **Validate** runs again across the report. | A revised report and a record of the edits and checks |
| Execution | A separate Python policy evaluates the final results and any required approvals. | A version-specific release decision |

## Instruct

The [extraction prompt](pce/extraction.py) asks Mellea’s `instruct()` to identify individual claims in text, tables, and footnotes. A Pydantic schema records the exact wording, location, citations, and dependencies.

The nine claim types are financial facts, transactions, calculations, forecasts, assumptions, methods, judgments, recommendations, and reported research actions. For a calculation, the output also links each input to the claim that supplies it.

Extraction must preserve mistakes. If a report says sales fell by 0.5%, the extracted claim must retain the decline. Whether the source actually reports growth belongs to Validate.

### Claim-driven planning

Run the synthetic acquisition example from the repository root:

```sh
python -m pce.pipeline examples/planning --planning-only --out history/planning
```

This runs Claim IVR and writes `planning.json` with the claim table, source catalog, citation attribution, dependencies, checks, and evidence requests. The planning entry point defaults to `real-report` when no policy is supplied. It accepts `report.md` or `report.txt`, a `mock.json` with responses for Claim IVR, and optional `sources.json` and `policy.json`. Python parses report citations and preserves zero-based line and character offsets. Ambiguous references remain unconfirmed. The existing full review uses the same planning stage and resolves only operator-supplied sources.

The example scripts claim extraction and coverage judgments. Python checks their output, builds the catalog, validates the dependency graph, and routes the checks. Planning makes no financial judgment and does not fetch the sample URLs. Evidence requests keep reported amounts and dates separate from the fields to verify independently.

### Verification inputs

`--inputs-only` runs the same report pipeline through planning, source retrieval and input mapping. It writes `verification_inputs.json` before financial checks. The output includes candidate observations, their source version or digest, upstream claim and version references, registry rules, and available or missing research records.

The [acceptance case](examples/verification-inputs/) uses the Whole Foods merger proxy and the existing Apple FY2024 Inline XBRL fixture. Copy the case folder to a working directory and save the [SEC proxy snapshot](https://www.sec.gov/Archives/edgar/data/865436/000157104917006849/t1702075-defm14a.htm?download=1) there as `whole-foods-sec.htm`. The catalog pins its SHA-256. Set `XBRL_DIR` to the directory described in the [XBRL setup](examples/xbrl/README.md).

```powershell
python -m pce.pipeline path/to/case --inputs-only --xbrl $env:XBRL_DIR --out history/inputs
```

Add `--https` to retrieve URL-only catalog entries. Text locations use zero-based character offsets in the decoded text or normalized HTML body. Inline XBRL locations use the pinned document, tagged fact and context IDs. The example scripts Claim and text-evidence responses. Python checks quoted text and locators, normalizes numeric literals, queries Arelle data and maps candidates. Candidate associations and Python checks leave semantic and human confirmation open.

Use `--live` with `PCE_MODEL`, `OPENAI_API_KEY` and optional `OPENAI_BASE_URL` for a compatible OpenAI Chat Completions model with JSON mode. Mellea handles calls and local schema validation. Set credentials in the environment outside the repository.

### End-to-end claim-driven review

Copy [the merger example](examples/claim-driven/) to a working directory and place the pinned SEC snapshot described above in it. Run:

```powershell
python -m pce.pipeline path/to/case --claim-driven --out history/claim-driven
```

The output uses the existing `verification.json`, `revised.md` and `release_decision.json`. Add `--live` for a configured backend and `--https` to retrieve URL-only entries. The command without `--claim-driven` continues to use the existing manually configured review path.

The `reference_price_basis` policy can require the last trading day before announcement. The deterministic proxy reader supports explicit issuer disclosures for this basis and certain signed cash merger terms. It compares the disclosed date with the reported and configured dates independently. A conflicting configured date blocks simulated release even after an evidence-grounded repair. Missing or ambiguous disclosures need review. Other text candidates remain subject to endorsement or an existing verification path. The example scripts the model responses and exercises the actual repair, recalculation, and release policy.

## Validate

Before financial checks, [coverage review](pce/coverage.py) compares the original report with the extracted claims. Python checks spans, numbers and explicit qualifications. A separate Mellea call reviews the whole report, including skipped blocks. The offline example scripts that response. Unresolved gaps or a missing or invalid review stop processing for human review. [See the response order and audit fields](docs/pipeline.md#extraction-coverage).

The [rule router](pce/routing.py) selects checks from the claim type, fields, dependencies, and task policy. It fixes the required checks before validation. The [evidence resolver](pce/evidence.py) uses the supplied source catalog to locate documents and financial data. Mellea’s `validate()` runs custom `Requirement` functions against that evidence.

The **20 checks** below fall into three groups. Each claim receives the applicable subset. The method codes describe how the system reaches a judgment.

| Code | Method | How it works |
| --- | --- | --- |
| **D** | Deterministic | Python compares fields, applies rules, or recomputes values. XBRL can supply structured evidence. |
| **S** | Semantic | An LLM assesses meaning against cited text. Python checks the quoted evidence. Semantic tests use scripted judgments. |
| **H** | Hybrid | Python applies financial rules. When the task requests semantic review, the system also evaluates the model’s judgment. Otherwise only the deterministic checks run. |

### Financial facts

| Check | What the verifier checks | Method and technology |
| --- | --- | --- |
| F1 · Source support | Does the cited passage support the claim, including qualifications and transaction conditions? | **S** · LLM interface + Python quote matching |
| F2 · Value | Do the amount, sign, and direction agree with the evidence at the stated precision? | **D** · Python numeric comparison |
| F3 · Entity | Does the figure belong to the named company in the stated role? | **D** · Entity IDs and alias lookup |
| F4 · Accounting concept | Does the reported label mean the same thing as the disclosed metric? | **D** · Arelle, XBRL tags, concept registry |
| F5 · Period | Does the figure refer to the correct date or reporting interval? | **D** · Python date checks |
| F6 · Unit | Are the currency, measurement unit, and scale correct? | **D** · Unit and scale normalization |
| F7 · Reporting scope | Does the figure cover the group, the named product, or another specified scope? | **D** · XBRL dimensions and scope mapping |

**Current coverage.** F4 and F7 can also compare manually reviewed fields. The [Inline XBRL pilot](examples/xbrl/README.md) covers selected revenue and net income disclosures, including group and product examples, across three Apple and Microsoft filings. Additional metrics and reporting scopes need reviewed mappings.

### Calculations

| Check | What the verifier checks | Method and technology |
| --- | --- | --- |
| C1 · Financial logic | Is the method appropriate for the objective? Are the quantities comparable and components counted once? | **H** · Python rules + optional LLM review |
| C2 · Inputs | Does each input use the verified value, role, and reference date? | **D** · Claim dependencies and field matching |
| C3 · Assumptions | Are forecasts distinguished from facts, supported by disclosed sources, and consistent across scenarios? | **H** · Python constraints + optional LLM review |
| C4 · Formulas | Does the stated formula match the selected financial definition? | **D** · Formula registry |
| C5 · Code | Does the supplied expression implement the reference formula? | **D** · Restricted arithmetic tree and normalized inputs |
| C6 · Accounting consistency | Are entities, currencies, dimensions, scopes, and dates compatible across inputs? | **D** · Python consistency rules |
| C7 · Numerical results | Does independent recalculation from verified inputs reproduce the reported result? | **D** · Python recalculation and rounding |

The [financial calculation registry](docs/financial-calculation-registry.md) implements **98 named calculations**. It covers profitability, growth, balance sheets, cash flow, valuation, transaction terms, financing, pro formas, and investment returns. Each ID selects one documented method. The original six IDs still work. See [pce/registry](pce/registry) for the executable definitions.

The verifier uses curated concepts, bindings, source versions, periods, and method policies. A calculation can consume another certified, exact result in the same report round. After an edit the pipeline rebuilds these dependencies. Forecast and assumption inputs require C3 review. C5 compares restricted arithmetic trees and cannot verify arbitrary code, numerical solvers, or every long schedule.

Coverage counts implemented methods. Extraction still uses scripted or supplied fields. Reviewers establish the appropriate definition, completeness of adjustments, credibility of forecasts, and relevance of evidence. The registry cannot determine whether a transaction is advisable. Delivery remains simulated.

### Agent trace

| Check | What the verifier checks | Method and technology |
| --- | --- | --- |
| T1 · Evidence links | Can each citation be traced to the specified document and quoted passage? | **D** · Reference IDs, access records, text offsets |
| T2 · Research steps | Do the recorded steps use the required tools and pass the right outputs to later steps? | **D** · Event logs and dependency checks |
| T3 · Source versions | Was the requested document version used consistently? | **D** · Version metadata and revision order |
| T4 · Input versions | Can each calculation input be traced to the correct version of a source field? | **D** · Versioned input bindings |
| T5 · Task constraints | Were the sources permitted and publicly available by the research cutoff? | **D** · Timestamp and source-type filters |
| T6 · Required approvals | Was the approval valid for this reviewer, scope, and version at the decision time? | **D** · Permission, expiry, and revocation checks |

**Current coverage.** The system checks supplied logs and approval records. Internal consistency alone cannot prove that a research step occurred or authenticate the reviewer.

### Interpreting results

A completed check returns **Pass**, **Fail**, or **Unresolved**. A **Blocked** check must wait for a prerequisite. The system records disagreements between methods. A semantic Pass cannot override a confirmed numerical error or replace missing evidence.

## Repair

The [repair module](pce/revision.py) uses the failed check and its evidence to decide whether it can propose a correction.

| Repair path | When it applies | What happens |
| --- | --- | --- |
| Deterministic | A value, scale, or calculated result has a unique supported correction. | Python corrects the field or recomputes the result. |
| Semantic | The evidence contradicts a text claim. | Mellea requests a supported excerpt or a constrained rewrite. Python checks the source location and required terms. |
| Human review | Evidence is insufficient, the edit is ambiguous, or a repair introduces an error. | The system records the issue and stops automatic release. |

The [pipeline](pce/pipeline.py) updates **one claim at a time**, refreshes dependent inputs, and rechecks **every claim**. Each accepted edit increments the claim and report versions. The default limit is two automatic edits per claim. The original report stays intact. If an edit cannot be placed reliably in the revised copy, release is blocked.

## Execution

The [release policy](pce/release_policy.py) evaluates the final report version and its required check results. Changes to the report, evidence, policy, or results invalidate earlier approvals.

- **AUTHORIZED** — All required checks pass and any mandatory approvals are valid.
- **AUTHORIZED_WITH_DISCLOSURE** — A financial advisor has accepted each disclosed unresolved item for this version. Those items remain unresolved in the record.
- **PENDING_REVIEW** — A required review or approval is outstanding.
- **WITHHELD** — A failure, blocked or unexecuted required check, system error, or unsafe report edit prevents release.

The prototype always records `delivery_permitted: false`. It never sends a report.

## Example · How a 25% premium became 11.11%

In the [synthetic report](examples/pipeline/report.md), a buyer offers $100 per share. The report uses an unaffected share price of $80. That gives a premium of 25%. The [cited evidence](examples/pipeline/sources.json) puts the share price at **$90** on the reference date.

The verifier corrects one claim at a time and rechecks the full report after each edit.

| Report version | Unaffected price | Reported premium | What the verifier finds |
| --- | ---: | ---: | --- |
| v0 · Original | $80 | 25% | The price fails the value check (F2). The dependent premium check (C7) is blocked. |
| v1 · Price corrected | $90 | 25% | The price passes. Recalculation now exposes the stale premium. |
| v2 · Premium corrected | $90 | 11.11% | The reported premium matches `(100 − 90) / 90`, rounded to two decimal places as a percentage. |

The first failure points to the price. Once that input is reliable, the verifier can identify the second error. The audit preserves both edits and all three rounds.

[Revised report](examples/outputs/pipeline/revised.md) · [Verification history](examples/outputs/pipeline/verification.json) · [Simulated decision](examples/outputs/pipeline/release_decision.json)

## Quick start

With Python 3.12 and [uv](https://docs.astral.sh/uv/) installed, run these commands from the repository root in PowerShell. The example works offline after installation.

```powershell
python -m venv --without-pip .venv
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pce.pipeline examples/pipeline --out history/pilot
```

On macOS or Linux, use `python3.12` to create the environment and replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

Expected output is `SIMULATION AUTHORIZED []`. Choose a fresh output directory for each run. Open `history/pilot/` to compare `original.md` with `revised.md`. Inspect `verification.json` for evidence, rule outcomes, and edits. Check `release_decision.json` for the decision and any remaining blockers.

### What the demo supplies

| Input | Role |
| --- | --- |
| [report.md](examples/pipeline/report.md) | The original report in UTF-8 Markdown or plain text |
| [mock.json](examples/pipeline/mock.json) | Scripted extraction and independent coverage review responses |
| [sources.json](examples/pipeline/sources.json) | A catalog mapping reference IDs to evidence, files, or URLs |
| [policy.json](examples/pipeline/policy.json) | Task requirements, claim bindings, formula definitions, and rounding rules |

The CLI currently requires all four files. An operator maps claims to tasks and references to sources. The pipeline can read supplied files and optionally fetch configured HTTPS URLs. It cannot yet discover every citation and locate the relevant financial evidence in an arbitrary report. See the [pipeline guide](docs/pipeline.md) for input formats, controls, and limitations.

## Reproduce and extend

| Start here | What you can inspect |
| --- | --- |
| [Deterministic baseline](docs/verification.md) | Structured claims, rule dependencies, independent recalculation, and [a sign error](examples/sign.json) |
| [Inline XBRL pilot](examples/xbrl/README.md) | Arelle extracts facts from Apple FY2024 and FY2025 and Microsoft FY2025 filings. The pilot pairs real disclosures with 21 synthetic claims. |
| [Extended checks](docs/review.md) | Evidence-grounded text repair, financial constraints, restricted Python expressions, logs, and approvals |
| [Report tests](tests/test_pipeline.py) | Nine end-to-end scenarios, including missing transaction conditions, stale approvals, and a repair that introduces a new error |

Run the test suite in the same environment.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Filing-dependent tests require the optional [XBRL setup](examples/xbrl/README.md). Keep private run directories out of version control. They can contain source excerpts, report text, and reviewer identifiers.

## Future work

1. **Integrate a live LLM through Mellea.** Replace scripted responses for extraction, semantic verification, and repair. Evaluate each step against independently reviewed claims and evidence.
2. **Expand financial logic and assumption checks.** Add criteria for valuation methods, synergy estimates, integration costs, and the link between financial evidence and acquisition recommendations.
3. **Automate evidence matching.** Follow report citations to exact filing facts and transaction clauses. Extend the XBRL registry to more metrics and reporting scopes.
4. **Test on real research reports.** Compare deterministic and hybrid verification on acquisition and shell-company screening reports. Measure missed errors and errors introduced by repair, and study how materiality should affect release decisions.
