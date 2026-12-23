"""Generate synthetic fixtures only. Never load labels into the engine."""

import json
from pathlib import Path

from pce.models import VerificationContext


def build(name):
    def base(value, concept="revenue", **opts):
        return dict(
            {
                "value": value,
                "entity": "Issuer A",
                "concept": concept,
                "scope": "consolidated",
                "period": "FY",
                "start": "2025-01-01",
                "end": "2025-12-31",
                "currency": "USD",
                "unit": "money",
            },
            **opts,
        )

    def price(value, role, day):
        return base(
            value, role, period="instant", start=None, end=day, unit="per_share"
        )

    report = {
        "id": "claim-1",
        "text": "Synthetic disclosure",
        "extraction": "manual",
        "downstream": ["conclusion-2"],
        "citations": [
            {"evidence": "E1", "document": "D", "quote": "Synthetic", "offset": 0}
        ],
    }
    e = {
        "source": "fixture://D/v1",
        "document": "D",
        "version": "v1",
        "extraction": "manual",
        "verified_by": "fixture curator",
        "independent": True,
        "kind": "filing",
        "published": "2026-02-20T10:00:00-05:00",
    }
    req = {
        "case_id": name,
        "synthetic": True,
        "claim": report,
        "evidence": {"E1": e},
        "versions": {"D": "v1"},
    }
    profiles = {"structured": ["F2"]}
    source = {"a": base("500", scale="million")}
    if name == "sign":
        source = {
            "a": base(
                "+0.5",
                "sales_change",
                direction="increase",
                unit="percent",
                currency=None,
            )
        }
        report.update(
            text="Sales fell 0.5%.",
            facts={"a": dict(source["a"], value="−0.5", direction="decrease")},
        )
        e["text"] = "Synthetic sales change +0.5%."
    elif name in ("unit-good", "unit-bad"):
        v = "0.5" if name == "unit-good" else "500"
        report.update(
            text=f"Revenue USD {v} billion.",
            facts={"a": dict(source["a"], value=v, scale="billion")},
        )
    elif name.startswith("period"):
        report.update(
            text="Q4 revenue USD 500 million.",
            facts={"a": dict(source["a"], period="Q", start="2025-10-01")},
        )
    elif name == "cutoff":
        req.update(
            cutoff="2026-01-31T23:59:59Z",
            require_links=True,
            allowed_sources=["filing"],
        )
        report.update(text="Revenue USD 500 million.", facts=source)
        profiles = {"trace": ["T1", "T3", "T5"], "combined": ["F2", "T1", "T3", "T5"]}
    elif name in ("premium", "wrong-input"):
        wrong = name == "wrong-input"
        source = {
            "a": price("120", "offer_price", "2026-01-10"),
            "b": price(
                "100", "unaffected_price", "2026-01-09" if wrong else "2026-01-08"
            ),
        }
        e["text"] = (
            "Synthetic offer USD 120, reference USD 100 on " + source["b"]["end"]
        )
        v = "20" if wrong else "25"
        report.update(
            text=f"USD 120 vs USD 100 implies {v}% premium.",
            facts=source,
            calculation={
                "formula": "premium",
                "inputs": {"offer_price": "a", "unaffected_price": "b"},
                "baseline": "2026-01-08",
                "definition_source": "Synthetic policy P1",
                "observed": "(offer_price-unaffected_price)/unaffected_price"
                if wrong
                else None,
                "result": {"value": v, "unit": "percent"},
            },
        )
        profiles = {
            "numerical": ["C7"],
            "full_calculation_phase1": ["C2", "C4", "C6", "C7"],
            "combined": ["C4", "C7", "T1", "T3"],
            "arithmetic": ["C7.1"],
        }
    else:
        raise ValueError(name)
    e.setdefault("text", "Synthetic revenue USD 500 million FY2025.")
    e["facts"] = source
    report["bindings"] = {
        k: {
            "evidence": "E1",
            "field": k,
            "used_version": "v1",
            "attribution_confirmed": name != "period-unknown",
        }
        for k in source
    }
    req["profiles"] = [{"name": n, "required": v} for n, v in profiles.items()]
    return VerificationContext.model_validate(req)


CASES = [
    "sign",
    "unit-good",
    "unit-bad",
    "period-misuse",
    "period-unknown",
    "premium",
    "cutoff",
    "wrong-input",
]

if __name__ == "__main__":
    for name in CASES:
        Path("examples", name + ".json").write_text(
            build(name).model_dump_json(indent=2, exclude_none=True), encoding="utf8"
        )
    ctx = build("premium")
    for name, value in [("claim", ctx.claim), ("evidence", ctx.evidence["E1"])]:
        Path("templates", name + ".json").write_text(
            value.model_dump_json(indent=2), encoding="utf8"
        )
    Path("templates/request.schema.json").write_text(
        json.dumps(VerificationContext.model_json_schema(), indent=2), encoding="utf8"
    )
    Path("templates/ground_truth.json").write_text(
        json.dumps(
            [
                {
                    "case_id": "premium",
                    "claim_id": "claim-1",
                    "claim_version": 0,
                    "rule_id": "C7",
                    "target": "claim-1",
                    "expected_verdict": "FAIL",
                    "expected_value": "20",
                    "unit": "percent",
                    "reason": "Synthetic label only",
                    "evidence_ids": ["E1"],
                    "annotator": "replace",
                    "independent_repair_evaluation": "PENDING",
                }
            ],
            indent=2,
        ),
        encoding="utf8",
    )
