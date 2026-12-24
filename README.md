# PCE-IVR

Exploring the implementation of PCE for reliable Deep Research Agents using IBM Mellea’s Instruct–Validate–Repair (IVR) framework.

## Overview

A financial research agent can calculate a premium correctly using the wrong reference date. PCE (Proposal–Certification–Execution) separates the proposed claim from the decision to use it. This repository investigates how to check the evidence and calculations behind that decision.

## Current implementation

Phase 1 provides a deterministic baseline for structured financial claims. It uses [IBM Mellea](https://github.com/generative-computing/mellea) 0.9.0 offline. Mellea runs custom requirements on an existing claim. Python applies the financial rules, selects permitted repairs and revalidates each candidate. No model server or API key is required.

An optional [Inline XBRL pilot](examples/xbrl/README.md) checks accounting concepts (F4) and reporting scope (F7) against Apple FY2024, Apple FY2025 and Microsoft FY2025 disclosures. It uses Arelle in a separate environment. The default commands below run without Arelle or filing downloads.

## Verification framework

- **Financial facts** cover values, entities, periods and units.
- **Calculations** cover inputs, recognized formulas, accounting constraints and independent recalculation.
- **Observable trace** covers citations, source and input versions, and task constraints.

A rule returns **Pass** when the evidence satisfies the check, **Fail** when it establishes a violation, or **Unresolved** when it cannot settle the question. Each certification profile specifies required checks before validation. A certificate covers only the checks performed for that claim version. The history preserves failed attempts and up to two rounds of structured repairs.

See [verification details](docs/verification.md) for dependencies, input conventions and decision rules.

## Installation

Tested with Python 3.12.10 and uv 0.9.5 on Windows. From the repository root in PowerShell, run the following commands.

```powershell
python -m venv --without-pip .venv
uv pip install --native-tls --index-url https://pypi.org/simple -r requirements.txt
uv pip check
```

## Quick start

```powershell
.\.venv\Scripts\python.exe -m pce examples/sign.json
.\.venv\Scripts\python.exe -m pce (Get-ChildItem examples/*.json).FullName --out history
```

Each run writes a new JSON history. Compare the first attempt with the final decisions. Run IDs and timestamps vary.

## Synthetic examples

The eight baseline examples use synthetic claims and evidence. The XBRL pilot pairs 21 synthetic claims with public filing data.

| Input | What to inspect | Recorded run |
| --- | --- | --- |
| [Sign](examples/sign.json) | F2 detects a sign error. The corrected field passes re-validation. | [History](examples/outputs/sign.json) |
| [Wrong input](examples/wrong-input.json) | Arithmetic passes. The calculation fails because the reference price uses the wrong date. | [History](examples/outputs/wrong-input.json) |

## Testing

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The context regression test intentionally triggers a SimpleContext warning and intercepts SDK requests locally.

## Limitations

The baseline relies on curated fields. Repairing a field leaves the report text unchanged. Re-certification does not establish independent repair success. We have not validated live LLM semantic checks or measured accuracy on real agent reports. Engineering tests do not measure detection accuracy on real reports.

## Roadmap

Planned work includes local model evaluation, hybrid verification, independent evaluation on financial cases and report-level integration.
