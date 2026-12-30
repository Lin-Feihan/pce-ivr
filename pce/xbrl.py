"""Opt-in offline extraction from pinned 10-K Inline XBRL documents."""

import argparse
import json
from collections import Counter
from decimal import Decimal
from functools import partial
from hashlib import sha256
from pathlib import Path

from defusedxml.ElementTree import parse

from .engine import certify
from .models import Evidence, FinancialFact, VerificationContext
from .xbrl_checks import DEFAULTS, Input, safe_repair, verify

XBRLI = "{http://www.xbrl.org/2003/instance}"
USD = "{http://www.xbrl.org/2003/iso4217}USD"


def configuration(path, policy_path=Path("policies/xbrl.json")):
    """Resolve approved axis names in the filing's taxonomy release."""
    config = json.loads(path.read_bytes())
    policy = json.loads(policy_path.read_bytes())
    config["concepts"] = policy["concepts"]
    config["sha256"].update(policy["sha256"])
    for filing in config["filings"].values():
        for scope, dimensions in filing["scopes"].items():
            filing["scopes"][scope] = {
                policy["axes"][axis].replace("YEAR", filing["taxonomy"]): member
                for axis, member in dimensions.items()
            }
    return config


def checked(root, name, config):
    path = root / name
    if sha256(path.read_bytes()).hexdigest() != config["sha256"][name]:
        raise ValueError(f"Source digest mismatch: {name}")
    return path


def definitions(root, config, year):
    """Check approved roles against the actual FASB release and retain its labels."""

    def read(suffix):
        return parse(checked(root, "us-gaap-" + suffix, config)).getroot()

    schema = read(year + ".xsd")
    ns = schema.attrib["targetNamespace"]
    entries = {
        e.get("name"): e
        for e in schema.findall("{http://www.w3.org/2001/XMLSchema}element")
    }
    roles = {}
    for role, name in config["concepts"].items():
        e = entries[name]
        if (
            e.get("type") != "xbrli:monetaryItemType"
            or e.get(XBRLI + "periodType") != "duration"
        ):
            raise ValueError("Unsupported taxonomy type")
        roles["{" + ns + "}" + name] = {"role": role, "name": name}
    for prefix, kind in [("lab", "label"), ("doc", "documentation")]:
        labels = {
            e.get("id"): e.text
            for e in read(f"{prefix}-{year}.xml").iter(
                "{http://www.xbrl.org/2003/linkbase}label"
            )
        }
        for info in roles.values():
            info[kind] = labels[f"lab_{info['name']}_{kind}_en-US"]
    return roles


def scope_for(policy, dims):
    matches = [k for k, v in policy["scopes"].items() if v == dims]
    if len(matches) > 1:
        raise ValueError("Ambiguous scope configuration")
    return matches[0] if matches else None


def extract(root, config, name, taxonomy):
    from arelle import FunctionIxt
    from arelle.api.Session import Session
    from arelle.RuntimeOptions import RuntimeOptions

    policy = config["filings"][name]
    path = checked(root, name, config)
    records = {}
    with Session() as session:
        # Only extract facts. No remote schema resolution or DTS validation.
        session.run(
            RuntimeOptions(
                entrypointFile=str(path.resolve()),
                internetConnectivity="offline",
                skipDTS=True,
                keepOpen=True,
                logFile="logToBuffer",
            )
        )
        (model,) = session.get_models()
        diagnostics = Counter(map(str, model.errors))
        if any(
            not e.endswith((":missingReferences", ":invalidTransformation"))
            for e in diagnostics
        ):
            raise ValueError(dict(diagnostics))
        for f in model.facts:
            tag = f.qname.clarkNotation
            if tag not in taxonomy or f.isNil:
                continue
            c = f.context
            if (
                c.entityIdentifier != ("http://www.sec.gov/CIK", policy["cik"])
                or not c.isStartEndPeriod
            ):
                continue
            dates = [
                c.findtext(XBRLI + "period/" + XBRLI + k)
                for k in ("startDate", "endDate")
            ]
            if dates != [policy["start"], policy["end"]]:
                continue
            num, den = f.unit.measures
            if (
                den
                or [u.clarkNotation for u in num] != [USD]
                or f.get("decimals") != "-6"
            ):
                continue
            if (
                c.segNonDimValues
                or c.scenNonDimValues
                or any(not d.isExplicit for d in c.qnameDims.values())
            ):
                continue
            dims = {
                a.clarkNotation: d.memberQname.clarkNotation
                for a, d in c.qnameDims.items()
            }
            scope = scope_for(policy, dims)
            if not scope:
                continue
            role = taxonomy[tag]["role"]
            field = role + "/" + scope
            fmt = f.format
            if fmt and fmt.localName not in FunctionIxt.ixtNamespaceFunctions.get(
                fmt.namespaceURI, {}
            ):
                raise ValueError("Unrecognized selected fact transformation")
            value = Decimal(f.value)
            raw = Decimal("".join(f.itertext()).strip().replace(",", ""))
            if value != raw.scaleb(int(f.get("scale", "0"))) * (
                -1 if f.get("sign") == "-" else 1
            ):
                raise ValueError("Inline value mismatch")
            if not value.is_finite() or value % 1000000:
                raise ValueError("Unexpected precision")
            data = {
                "entity": policy["cik"],
                "concept": role,
                "scope": scope,
                "period": "FY",
                "start": dates[0],
                "end": dates[1],
                "value": str(int(value / 1000000)),
                "unit": "money",
                "currency": "USD",
                "scale": "million",
                "disclosed_places": 0,
            }
            rec = records.setdefault(
                field,
                {
                    "data": data,
                    "tag": tag,
                    "dimensions": dims,
                    "unit": USD,
                    "occurrences": [],
                },
            )
            if rec["data"] != data:
                raise ValueError("Conflicting duplicate facts: " + field)
            rec["occurrences"].append(
                {
                    "id": f.id,
                    "format": fmt.clarkNotation if fmt else None,
                    "context": c.id,
                    "unit_ref": f.get("unitRef"),
                    "value": f.value,
                    "decimals": f.get("decimals"),
                }
            )
        return {
            "document": name,
            "policy": policy,
            "sha256": config["sha256"][name],
            "taxonomy": taxonomy,
            "records": records,
            "diagnostics": dict(diagnostics),
            "fact_count": len(model.facts),
        }


def load(root, config, *, names=None, errors=None):
    cache = {}
    for name, p in config["filings"].items():
        if names is not None and name not in names:
            continue
        y = p["taxonomy"]
        try:
            if y not in cache:
                cache[y] = definitions(root, config, y)
            yield extract(root, config, name, cache[y])
        except (OSError, ValueError) as exc:
            if errors is None:
                raise
            errors[name] = type(exc).__name__


def filing_evidence(filing):
    p = filing["policy"]
    name = filing["document"]
    src = f"https://www.sec.gov/Archives/edgar/data/{int(p['cik'])}/{p['accession'].replace('-', '')}/{name}"
    return Evidence(
        source=src,
        document=name,
        version=p["accession"],
        kind="10-K",
        extraction="Arelle offline Inline XBRL",
        independent=True,
        verified_by="Pinned disclosure independent of synthetic claims only",
        text=json.dumps(filing, sort_keys=True),
        facts={k: FinancialFact(**v["data"]) for k, v in filing["records"].items()},
    )


def run(case, filing):
    p = filing["policy"]
    roles = {i["role"] for i in filing["taxonomy"].values()}
    labels = {r: r for r in roles}
    labels.update({tag: info["role"] for tag, info in filing["taxonomy"].items()})
    for alias, role in p["aliases"].items():
        if role not in roles or labels.setdefault(alias, role) != role:
            raise ValueError("Invalid alias")
    evidence = filing_evidence(filing)
    ctx = VerificationContext(
        case_id=case.case_id,
        claim=case.claim,
        synthetic=True,
        evidence={"filing": evidence},
        profiles=case.profiles,
        max_repairs=case.max_repairs,
    )
    verifier = partial(verify, labels=labels, parents=p["parents"], scopes=p["scopes"])
    return certify(ctx, verifier=verifier, planner=safe_repair, registry=DEFAULTS)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("config", type=Path)
    ap.add_argument("cases", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    config = configuration(args.config)
    filings = {f["document"]: f for f in load(args.folder, config)}
    histories = []
    for item in json.loads(args.cases.read_bytes()):
        filing = filings[item.pop("document")]
        h = run(Input.model_validate(item), filing)
        print(
            h.request.case_id,
            [
                (r.rule, r.verdict or r.status)
                for r in h.attempts[0].results
                if r.rule in ("F4", "F7", "F2")
            ],
        )
        histories.append(h.model_dump(mode="json"))
    with args.out.open("x", encoding="utf8") as out:
        json.dump(
            {"config": config, "filings": filings, "histories": histories},
            out,
            indent=2,
        )


if __name__ == "__main__":
    main()
