# PCE-IVR

**Verifying and repairing financial reports from deep research agents**

A research agent reports a **25% acquisition premium**. The arithmetic checks out. The cited source gives a different share price. What else in the report needs to change?

PCE-IVR traces financial claims to their evidence, checks calculations against verified inputs, and records how each correction affects the rest of a report. It implements **Proposal–Certification–Execution (PCE)** using [IBM Mellea](https://github.com/generative-computing/mellea)'s **Instruct–Validate–Repair (IVR)** workflow.

[Walk through the example](#how-a-25-premium-became-1111) · [Run it locally](#quick-start) · [Explore the checks](#what-gets-checked) · [Roadmap](#roadmap)

> **Current status** — Offline research prototype. The demo runs Mellea with scripted model responses and curated sources. Python checks the prices, recalculates the premium, applies edits, and evaluates release conditions. All delivery decisions are simulations. No model server or API key is required.

## How a 25% premium became 11.11%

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

## How PCE uses Mellea IVR

A report from an external deep research agent is the **proposal**. PCE separates the evidence for each claim from the decision to release a particular report version.

```mermaid
flowchart TD
    A[Original report] --> B[Instruct · Extract claims and dependencies]
    B --> C[Assign required checks]
    D[Source documents and records] --> E[Resolve evidence]
    C --> F[Validate · Check all claims]
    E --> F
    F --> G{Safe correction available?}
    G -->|Yes| H[Repair · Update one claim]
    H --> I[Refresh dependent inputs]
    I --> F
    G -->|No or budget reached| J[Check revised text against claims]
    J --> K[Execution · Evaluate release conditions]
    L[Disclosures and approvals] --> K
    K --> M[Simulated decision and audit record]
```

| Stage | Implementation |
| --- | --- |
| Proposal | [Extraction](pce/extraction.py) uses Mellea 0.9.0 `instruct()` with a Pydantic schema. It preserves source spans, references, and links between claims. |
| Certification | [Evidence resolution](pce/evidence.py) and [rule selection](pce/routing.py) prepare the checks. Custom Mellea `Requirement` functions run through `validate()`. Python retains the distinction between a failed check, insufficient evidence, and a blocked dependency. |
| Repair and re-certification | [Revision](pce/revision.py) applies supported numeric corrections or requests an evidence-backed text candidate through `instruct()`. The [report pipeline](pce/pipeline.py) refreshes inputs and reruns verification, with up to two automatic edits per claim by default. |
| Execution | [Authorization](pce/execution.py) evaluates the reviewed report version, evidence, results, disclosures, and required approvals. Changes to the reviewed snapshot invalidate prior approvals. |

## What gets checked

The verifier selects applicable checks from **20 rule families** before the first pass. A calculation, a transaction condition, and a claim about an agent's actions require different evidence.

| Target | Rules | Example question |
| --- | --- | --- |
| Financial facts | F1–F7 · Source support, value, entity, accounting concept, period, unit, reporting scope | Does the filing give this revenue for the entire group or for one product? |
| Calculations | C1–C7 · Financial logic, inputs, assumptions, formulas, code, accounting consistency, numerical results | Does the premium use the correct reference price and date? |
| Agent trace | T1–T6 · Evidence links, research steps, source versions, input versions, task constraints, required approvals | Does the approval cover the version under review? |

A semantic judgment cannot override a confirmed numerical error or supply missing evidence. A **blocked** check identifies a dependency that must be resolved before the check can run.

### When can a report be released?

- **AUTHORIZED** — All required checks pass and any mandatory approvals are valid.
- **AUTHORIZED_WITH_DISCLOSURE** — A financial advisor has accepted each disclosed unresolved item for this version. Those items remain unresolved in the record.
- **PENDING_REVIEW** — A required review or approval is outstanding.
- **WITHHELD** — A failure, blocked or unexecuted required check, system error, or unsafe report edit prevents release.

The prototype always records `delivery_permitted: false`. It never sends a report.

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
