# Cross-filing Inline XBRL pilot

The 21 structured claims are synthetic. The underlying disclosures are real. Filing digests are in registry.json and FASB digests are in [the shared policy](../../policies/xbrl.json). Use a separate environment and an external directory for the source files. Keep the original byte encoding and line endings.

## Sources

Use the pinned [EdgarTools snapshot](https://github.com/dgunning/edgartools/tree/428d4792e283ab0060bc259851e93891f937effe) for the filing copies.

- [Apple FY2024](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm) uses aapl-20240928.htm from data/sgml/0000320193-24-000123.txt. Extract the named document without SGML wrappers, from its XML declaration through the final LF. The optional instance check uses aapl-20240928_htm.xml from the same submission, extracted the same way.
- [Apple FY2025](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm) uses aapl-20250927.htm from tests/cassettes/filing_0000320193-25-000079.yaml. Read the first interaction's response body (string) using yaml.safe_load. Decompress gzip if present. Use the first document's XBRL body from the XML declaration through the newline after the closing html tag. Exclude the SGML wrappers.
- [Microsoft FY2025](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm) uses msft-20250630.htm from tests/fixtures/html/msft/10k/msft-10-k-2025-07-30.html, renamed without editing.
- Download us-gaap-YEAR.xsd, us-gaap-lab-YEAR.xml and us-gaap-doc-YEAR.xml for each year from https://xbrl.fasb.org/us-gaap/YEAR/elts/ (2024 and 2025). Microsoft FY2025 uses the 2024 release.

## Run from the repository root (PowerShell)

Place the nine required files in data/xbrl and activate a separate Python 3.12 environment with pip.

    python -m pip install -r requirements-xbrl.txt
    $env:XBRL_DIR = (Resolve-Path data/xbrl).Path
    python -m pce.xbrl $env:XBRL_DIR examples/xbrl/registry.json examples/xbrl/claims.json --out history-pilot.json
    python -m unittest discover -s tests -v

Choose a fresh output filename. For the extra XML comparison set $env:APPLE_FY24_DIR to the directory containing the optional XML file before running tests. The baseline does not import Arelle. The new tests skip if XBRL_DIR is unset.

## Evidence policy

The registry approves two duration monetary concepts for these filings. The FASB schema determines the namespace and type. Documentation and standard labels are retained for review. Only exact registered QNames (Clark notation), canonical roles and approved filing aliases resolve. Confirm the role definitions, filing period, entity, alias list, scope maps and parent relationships before adding another filing. Empty dimensions represent the consolidated lines only under this reviewed configuration. A partial dimension match never establishes equivalence.

Binding fields identify evidence by role/scope within a filing. The claim's own role and scope are assessed separately. Explicit attribution is supplied by construction. Without it a discrepancy remains unresolved. Unsupported definitions and unrecognized scopes block dependent checks. Mellea runs offline using the existing engine. Only comparable numeric fields can be corrected automatically in these cases.

Arelle runs with skipDTS and no network. The history records missingReferences and invalidTransformation diagnostics for the filing. The pilot does not validate the full taxonomy network or all transformation formats. Selected amounts require recognized transformations, USD, decimals -6, exact dates and an independent check of displayed digits, sign and scale. Consistent duplicates retain their occurrence IDs. Conflicting duplicates stop extraction. The second reading uses the same disclosure and provides no independent financial corroboration.
