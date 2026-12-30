import json
import unittest
from pathlib import Path

from pce.extraction import Extraction, ScriptedBackend
from pce.pipeline import run_report_planning, run_report_review
from pce.report import parse_report
from pce.routing import Policy


ROOT = Path("examples/planning")


def case():
    return ROOT.joinpath("report.md").read_text(encoding="utf-8"), json.loads(
        ROOT.joinpath("mock.json").read_bytes()
    )


def item(claim_id, block, text, offset=0, **fields):
    return dict(id=claim_id, kind="transaction", block=block, offset=offset, text=text, **fields)


class Planning(unittest.TestCase):
    def test_demo_and_shared_review_planning(self):
        report, answers = case()
        policy = Policy(mode="real-report")
        audit = run_report_planning(report, policy, ScriptedBackend(answers))
        result = audit["planning"]
        self.assertEqual(result["status"], "PLANNED")
        self.assertEqual(result["coverage_status"], "PASS")
        self.assertEqual([c["business_type"] for c in result["claim_table"]], [
            "Fact", "Fact", "Calculation", "Assumption / Forecast", "Analysis", "Recommendation",
        ])
        self.assertEqual([s["source_id"] for s in result["source_catalog"]], ["source-1", "source-2"])
        self.assertEqual(result["dependency"]["topological_order"], [
            "offer", "baseline", "synergies", "premium", "pricing", "decision",
        ])
        plan = {p["claim_id"]: p for p in result["verification_plan"]}
        self.assertEqual(plan["premium"]["financial_requirements"]["formula_id"], "premium")
        self.assertEqual(
            {e["input_role"]: e["upstream_id"] for e in plan["premium"]["upstream"]},
            {"offer_price": "offer", "unaffected_price": "baseline"},
        )
        self.assertTrue({"C1", "C3"} <= set(plan["pricing"]["checks"]))
        self.assertTrue({"F1", "F2", "T1.1"} <= set(plan["offer"]["checks"]))
        for cid in ("premium", "synergies", "pricing", "decision"):
            self.assertNotIn("T1.1", plan[cid]["checks"])
            self.assertFalse(plan[cid]["external_evidence_request"])
        requests = {r["claim_id"]: r for r in result["evidence_requests"]}
        self.assertEqual(set(requests), {"offer", "baseline"})
        self.assertEqual(requests["baseline"]["source_ids"], ["source-2"])
        self.assertIn("version", requests["baseline"]["required_fields"])
        self.assertEqual(requests["baseline"]["reported"]["fact"]["value"], "41.76")
        self.assertNotIn("value", requests["baseline"])
        self.assertNotIn("end", requests["baseline"]["reported"]["fact"])
        self.assertEqual([call["format"] for call in audit["calls"]], ["Extraction", "CoverageReview"])

        def fetch(url):
            self.fail(f"Batch 1 tried to fetch {url}")

        _, review, gate = run_report_review(
            report, policy, {}, ScriptedBackend(answers), fetch=fetch,
        )
        self.assertEqual(review["planning"], result)
        self.assertEqual(review["plan"], {cid: p["checks"] for cid, p in plan.items()})
        self.assertEqual(gate["decision"], "WITHHELD")

    def test_reference_formats_and_verbatim_offsets(self):
        report = (
            "| Bid was USD 42. | [1] |\r\n"
            "The [market close](https://example.invalid/q(1)?y=2026) was USD 41.76.\r\n"
            "The board met. https://example.invalid/q(1)?y=2026\r\n"
            "The vote was delayed. [^memo]\r\n"
            "[^memo]: https://example.invalid/memo-2026\r\n"
            "\r\nReferences\r\n"
            "1. Synthetic offer 2026 <https://example.invalid/offer>\r\n"
        )
        claims = [
            item("offer", 0, "Bid was USD 42.", 2, fact={"value": "42", "currency": "USD", "unit": "money"}),
            item("close", 1, report.splitlines()[1], fact={"value": "41.76", "currency": "USD", "unit": "money"}),
            item("meeting", 2, "The board met."),
            item("delay", 3, "The vote was delayed."),
        ]
        audit = run_report_planning(
            report, Policy(mode="real-report"), ScriptedBackend([{"items": claims}, {"gaps": []}]),
        )
        parsed = audit["planning"]
        self.assertEqual(audit["coverage_gaps"], [])
        self.assertEqual(len(parsed["source_catalog"]), 3)
        self.assertEqual(
            [(c["claim_id"], c["source_ids"]) for c in parsed["citation_attribution"]],
            [("offer", ["source-3"]), ("close", ["source-1"]), ("meeting", ["source-1"]), ("delay", ["source-2"])],
        )
        for row in parsed["source_catalog"]:
            for location in row["locations"]:
                line = report.splitlines()[location["block"]]
                self.assertTrue(line.startswith(location["text"], location["offset"]))

    def test_ambiguous_claims_and_conflicting_marker_stay_unconfirmed(self):
        report = (
            "A approved the deal and B rejected it. [1]\n"
            "C agreed. D abstained. [2]\n"
            "E agreed. [3]\n"
            "https://example.invalid/unattached\n"
            "References\n"
            "[1] https://example.invalid/first\n"
            "[2] https://example.invalid/second\n"
            "[3] https://example.invalid/third\n"
            "[3] https://example.invalid/fourth\n"
        )
        batch = Extraction(items=[
            item("a", 0, "A approved the deal"),
            item("b", 0, "B rejected it.", 24, references=[{"evidence": "source-2"}]),
            item("c", 1, "C agreed."),
            item("d", 1, "D abstained.", 10),
            item("e", 2, "E agreed."),
        ])
        parsed = parse_report(report)
        # Claims are normalized by their actual report positions.
        attached = parsed.attach(batch, ())
        links = list(parsed.links(batch.items))
        self.assertEqual(links[0]["candidate_claim_ids"], ["a", "b"])
        self.assertIsNone(links[0]["claim_id"])
        self.assertEqual(links[1]["claim_id"], "d")
        self.assertEqual(links[2]["source_status"], "unconfirmed")
        self.assertEqual(links[2]["candidate_claim_ids"], ["e"])
        self.assertEqual(links[3]["candidate_claim_ids"], [])
        self.assertFalse(attached.items[1].references)
        self.assertFalse(attached.items[4].references)

    def test_manual_catalog_and_explicit_rules_preserved(self):
        report, answers = case()
        manual = {"news": {"url": "https://example.invalid/offer-announcement"}}
        policy = Policy(mode="real-report", tasks={"decision": {"required": ["F1", "T2"]}})
        planning = run_report_planning(report, policy, ScriptedBackend(answers), manual)["planning"]
        self.assertEqual([s["source_id"] for s in planning["source_catalog"]], ["news", "source-1"])
        plan = {p["claim_id"]: p for p in planning["verification_plan"]}
        self.assertEqual(plan["offer"]["cited_source_ids"], ["news"])
        self.assertTrue({"F1", "T1.1", "T2"} <= set(plan["decision"]["checks"]))
        self.assertEqual(plan["decision"]["research_records"], {"research_trace": "needed"})
        request = next(r for r in planning["evidence_requests"] if r["claim_id"] == "decision")
        self.assertEqual(request["source_status"], "unconfirmed")

    def test_invalid_graph_and_uncertain_dependency(self):
        for depends, basis, reason in [
            (["decision"], {}, "cycle"),
            (["unknown"], {}, "dangling_dependency"),
            (["pricing"], {"other": "inferred"}, "invalid_dependency_basis"),
            (["pricing"], {"pricing": "unconfirmed"}, "unconfirmed_dependency"),
        ]:
            with self.subTest(reason=reason):
                report, answers = case()
                answers[0]["items"][-1].update(depends=depends, dependency_basis=basis)
                policy = Policy(mode="real-report", extraction_rounds=0)
                result = run_report_planning(report, policy, ScriptedBackend(answers))["planning"]
                self.assertEqual(result["status"], "REVIEW_REQUIRED")
                self.assertIn(reason, {issue["reason"] for issue in result["dependency"]["issues"]})
                if reason == "unconfirmed_dependency":
                    self.assertIn("F1", result["verification_plan"][-1]["checks"])
                else:
                    self.assertEqual(result["verification_plan"], [])

    def test_claim_ivr_repairs_missing_compound_clause(self):
        first = "The buyer agreed"
        second = "the seller declined."
        report = f"{first} but {second} [1]\nReferences\n[1] https://example.invalid/deal"
        a = item("buyer", 0, first)
        b = item("seller", 0, second, len(first) + len(" but "))
        backend = ScriptedBackend([{"items": [a]}, {"gaps": []}, {"items": [b]}, {"gaps": []}])
        audit = run_report_planning(report, Policy(mode="real-report"), backend)
        self.assertEqual(audit["coverage_status"], "PASS")
        self.assertEqual(len(audit["extraction_rounds"]), 2)
        self.assertEqual(len(audit["planning"]["claim_table"]), 2)
        self.assertIsNone(audit["planning"]["citation_attribution"][0]["claim_id"])
