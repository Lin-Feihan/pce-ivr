# PCE-IVR

PCE-IVR uses [IBM Mellea](https://github.com/generative-computing/mellea)'s **Instruct–Validate–Repair (IVR)** workflow to implement **Proposal–Certification–Execution (PCE)** for financial deep research agents.

The agent submits a research report as a **proposal**. During **certification**, the system checks the report’s claims against their sources, corrects errors when the evidence allows, and rechecks the report. **Execution** uses the results to decide whether that version of the report can be released.

[Instruct](#instruct) · [Validate](#validate) · [Repair](#repair) · [Execution](#execution) · [Quick start](#quick-start)

## How IVR implements PCE

| PCE stage | IVR step | What happens |
| --- | --- | --- |
| Proposal intake | **Instruct** | Turn report text, tables, and footnotes into claims linked to their original wording and citations. |
| Certification | **Validate** | Select the required financial checks for each claim and run them against the available evidence. |
| Certification | **Repair → Validate** | Correct one claim, refresh dependent inputs, and recheck every claim. |
| Execution | **Release decision** | Apply a separate authorization policy to the reviewed report, unresolved items, and approvals. |

```mermaid
flowchart TD
    A[Research report and citations] --> I[Instruct · Extract claims]
    I --> V[Validate · Run applicable checks]
    E[Source documents and records] --> V
    V --> D{Safe repair available within budget?}
    D -->|Yes| R[Repair · Revise one claim]
    R --> U[Refresh dependent inputs]
    U --> V
    D -->|No| S[Check report text against final claims]
    S --> X[Execution · Decide whether to release]
    F[Disclosures and approvals] --> X
```

> **Current implementation** — The offline prototype runs Mellea 0.9.0 with scripted model responses. Python runs the financial rules, recalculations, and release policy. The operator supplies source mappings and task requirements. All release decisions are simulated.

## Instruct

**What did the agent claim, and where did it say it?**

The [extraction prompt](pce/extraction.py) asks Mellea’s `instruct()` to split the report into individually checkable claims. A Pydantic schema defines the output. Each claim keeps its original text and location, cited references, and any links to other claims.

| Claim types | What extraction preserves |
| --- | --- |
| Financial facts and transactions | Entity, amount, sign, unit, period, reporting scope, and conditions |
| Calculations, forecasts, and assumptions | Reported result, stated formula, input roles, and dependencies |
| Methods, judgments, and recommendations | The reasoning as stated, qualifications, and supporting claims |
| Research actions | What the agent says it did. Actual tool logs and approvals come from external records. |

Extraction preserves errors for validation. If the report says sales **fell** by 0.5%, the extracted claim must retain that direction even when the source says sales **rose**. The pipeline checks source locations, numeric spans, and dependency links. How often a live model misses claims remains unmeasured.

## Validate

**Which checks apply, and what evidence can settle them?**

The [rule router](pce/routing.py) builds a plan from the claim type, extracted fields, dependencies, and task policy. It fixes the required checks before the first pass. A missing input cannot remove a required check.

The [evidence resolver](pce/evidence.py) maps references to supplied documents, configured URLs, or filing data. Mellea runs custom `Requirement` functions through `validate()`. The tables below map the **20 rule families** to their verification methods. Each claim runs the applicable subset.

### Financial facts

| ID | Check | Verification method |
| --- | --- | --- |
| F1 | Source support | Ask whether the cited text supports, contradicts, or leaves the claim open. Check quoted passages against their exact source offsets. |
| F2 | Value | Normalize comparable amounts and compare signs, direction, and values at the stated precision. |
| F3 | Entity | Match canonical identifiers, approved aliases, and entity roles. |
| F4 | Accounting concept | Map Inline XBRL tags through a reviewed concept registry, or compare curated concept fields. |
| F5 | Period | Match instant or duration periods and their dates. |
| F6 | Unit | Check currency, measurement units, and scale before comparing amounts. |
| F7 | Reporting scope | Match XBRL dimensions or curated scope fields to distinguish a consolidated figure from a product figure. |

The [XBRL pilot](examples/xbrl/README.md) uses Arelle on Apple FY2024 and FY2025 and Microsoft FY2025 filings. It covers selected revenue and net income facts with 21 synthetic claims.

### Calculations

| ID | Check | Verification method |
| --- | --- | --- |
| C1 | Financial logic | Check permitted methods, comparable economic bases, and repeated components. Apply configured criteria to judgments and recommendations as well as calculations. |
| C2 | Inputs | Trace each input to a verified fact and check its role, version, and reference date. |
| C3 | Assumptions | Check disclosure, forecast versus fact, source excerpts, bounds, and scenario ordering. |
| C4 | Formula | Compare the stated expression with registered financial formulas. |
| C5 | Code | Inspect a restricted Python expression as an abstract syntax tree and test it against a reference formula without executing submitted code. |
| C6 | Accounting consistency | Check that entities, currencies, dimensions, scopes, and dates are compatible across inputs. |
| C7 | Result | Recalculate from verified inputs. A separate arithmetic check can test the numbers as originally reported. |

### Agent trace

| ID | Check | Verification method |
| --- | --- | --- |
| T1 | Evidence links | Check citation coverage, document identity, quote offsets, and recorded access where required. |
| T2 | Research steps | Compare supplied events with required tools, step order, dependencies, and input/output links. |
| T3 | Source versions | Check requested document versions, supersession order, and mixed versions. |
| T4 | Input versions | Match each calculation input to the version of the source field used. |
| T5 | Task constraints | Compare publication timestamps and source types with the research cutoff and permitted sources. |
| T6 | Required approvals | Check authority, scope, decision time, expiry, revocation, and the approved version. |

### Combining results

F1 uses a semantic judgment. C1 and C3 can combine structured rules with a semantic review. The pipeline records disagreements. A semantic **Pass** cannot override a confirmed numerical error or replace missing evidence.

A completed check returns **Pass**, **Fail**, or **Unresolved**. **Blocked** means a prerequisite prevented the check from running. For example, the premium check waits until the reference price has been verified. Consistent logs alone cannot establish that an agent performed the recorded actions.

## Repair

**What can be corrected safely, and what must be checked again?**

[Repair](pce/revision.py) uses the failed rule, its feedback, and the supporting evidence to choose a correction.

| Path | How it works |
| --- | --- |
| Deterministic correction | For eligible F2, F6, and C7 failures, use a verified value, correct a scale error, or recompute a result. |
| Evidence-based text correction | For eligible F1 failures, use a cited excerpt or ask `instruct()` for a constrained rewrite. Check the evidence location, required terms, and numbers before accepting a rewrite candidate. |
| Human review | Keep the issue open when evidence is insufficient, the edit is ambiguous, or a candidate introduces a new error. |

The [report pipeline](pce/pipeline.py) applies **one edit at a time**. Each edit creates a new claim and report version. It refreshes dependent inputs and runs **all claims** through Validate again. The default limit is two automatic edits per claim.

The original report stays intact. The system writes changes to a separate copy only where it can locate the relevant text reliably. Overlapping edits or failed synchronization block release.

## Execution

The [release policy](pce/execution.py) evaluates the final report version and its required check results. Changes to the report, evidence, policy, or results invalidate earlier approvals.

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

[Revised report](examples/outputs/pipeline/revised.md) · [Verification history](examples/outputs/pipeline/verification.json) · [Simulated decision](examples/outputs/pipeline/execution.json)

## Quick start

With Python 3.12 and [uv](https://docs.astral.sh/uv/) installed, run these commands from the repository root in PowerShell. The example works offline after installation.

```powershell
python -m venv --without-pip .venv
uv pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pce.pipeline examples/pipeline --out history/pilot
```

On macOS or Linux, use `python3.12` to create the environment and replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.

Expected output is `SIMULATION AUTHORIZED []`. Choose a fresh output directory for each run. Open `history/pilot/` to compare `original.md` with `revised.md`. Inspect `verification.json` for evidence, rule outcomes, and edits. Check `execution.json` for the decision and any remaining blockers.

### What the demo supplies

| Input | Role |
| --- | --- |
| [report.md](examples/pipeline/report.md) | The original report in UTF-8 Markdown or plain text |
| [mock.json](examples/pipeline/mock.json) | Scripted model responses. In this example it supplies the extracted claims only. |
| [sources.json](examples/pipeline/sources.json) | A catalog mapping reference IDs to evidence, files, or URLs |
| [policy.json](examples/pipeline/policy.json) | Task requirements, claim bindings, formula definitions, and rounding rules |

The CLI currently requires all four files. An operator maps claims to tasks and references to sources. The pipeline can read supplied files and optionally fetch configured HTTPS URLs. It cannot yet discover every citation and locate the relevant financial evidence in an arbitrary report. See the [pipeline guide](docs/pipeline.md) for input formats, controls, and limitations.

## Reproduce and extend

| Start here | What you can inspect |
| --- | --- |
| [Deterministic baseline](docs/verification.md) | Structured claims, rule dependencies, independent recalculation, and [a sign error](examples/sign.json) |
| [Inline XBRL pilot](examples/xbrl/README.md) | Arelle extracts facts from Apple FY2024 and FY2025 and Microsoft FY2025 filings. The pilot pairs real disclosures with 21 synthetic claims. |
| [Extended checks](docs/review.md) | Evidence-grounded text repair, financial constraints, restricted Python expressions, logs, and approvals |
| [Report tests](tests/test_pipeline.py) | Eight end-to-end scenarios, including missing transaction conditions, stale approvals, and a repair that introduces a new error |

Run the test suite in the same environment.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Filing-dependent tests require the optional [XBRL setup](examples/xbrl/README.md). Keep private run directories out of version control. They can contain source excerpts, report text, and reviewer identifiers.

## Roadmap

The next milestone is to take a financial report and its citations from a research agent and produce a reviewable decision with less manual preparation.

1. **Connect a live model.** Measure which claims it misses and whether it preserves numbers, conditions, and uncertainty across text and tables.
2. **Automate evidence matching.** Link citations to filing facts and transaction clauses while preserving source versions and exact locations.
3. **Follow corrections through the analysis.** Test whether changes to inputs affect valuation assumptions, risk assessments, and recommendations. Independently review repairs for new errors.
4. **Evaluate on real research reports.** Compare deterministic and hybrid checks on acquisition and shell-company screening cases. Study how the importance of unresolved issues should affect release decisions.

The current tests establish behavior on controlled examples. Accuracy on real agent reports and the reliability of live model repairs remain open questions.
