import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pce.evidence import resolve
from pce.evidence_inputs import _check_observation, Observation, search_basis
from pce.extraction import ScriptedBackend
from pce.pipeline import run_report_review
from pce.routing import Policy


class VerificationInputs(unittest.TestCase):
    def test_retrieves_both_prices_and_repairs_an_invalid_locator(self):
        url = "https://filings.example/prices.txt"
        report = f"The unaffected closing price of Target was USD 99 per share. [1]\nReferences\n[1] {url}"
        text = (
            "Target's closing stock price before the offer was $31.25 per share on May 5, 2020.\n"
            "Target's closing stock price before the proxy filing was $45.75 per share on June 1, 2020."
        )
        fact = {
            "entity": "Target", "concept": "unaffected_price", "role": "target",
            "period": "instant", "scope": "common_stock", "unit": "per_share",
            "currency": "USD", "scale": "one",
        }
        item = {
            "id": "price", "kind": "fact", "block": 0, "offset": 0,
            "text": report.split(" [1]")[0],
            "event_time_basis": "Market close before the offer (May 9, 2020; $99)",
            "fact": {**fact, "value": "99"},
        }
        quotes = text.splitlines()
        first = {
            "window": 0, "quote": quotes[0], "offset": 1,
            "fact": {**fact, "value": "31.25", "end": "2020-05-05"},
            "event_time_basis": "Before the offer",
        }
        second = {
            "window": 0, "quote": quotes[1],
            "fact": {**fact, "concept": "closing_price", "value": "45.75", "end": "2020-06-01"},
            "event_time_basis": "Before the proxy filing",
        }
        backend = ScriptedBackend([
            {"items": [item]}, {"gaps": []},
            {"observations": [first, second]}, {"observations": [dict(first, offset=0)]},
        ])
        fetched = []

        def fetch(address):
            fetched.append(address)
            return 200, text.encode("utf-8")

        _, audit, gate = run_report_review(
            report, Policy(mode="real-report"), {}, backend, fetch=fetch, inputs_only=True,
        )
        self.assertIsNone(gate)
        self.assertEqual(fetched, [url])
        self.assertFalse(audit["rounds"])
        inputs = audit["verification_inputs"]
        matches = inputs["claim_inputs"]["price"]["external_evidence"]
        self.assertEqual(matches["status"], "CONFLICT")
        candidates = inputs["structured_evidence"]
        self.assertEqual({x["fact"]["value"] for x in candidates.values()}, {"31.25", "45.75"})
        self.assertEqual({x["fact"]["end"] for x in candidates.values()}, {"2020-05-05", "2020-06-01"})
        for candidate in candidates.values():
            self.assertIsNone(candidate["independent"])
            self.assertEqual(candidate["human_confirmation"], "unconfirmed")
            loc = candidate["locator"]
            self.assertTrue(text.startswith(loc["quote"], loc["offset"]))
            self.assertIn("end_date_present", candidate["python_checks"])
        payload = backend.calls[2]["payload"]
        self.assertNotIn("99", json.dumps(payload))
        self.assertNotIn("May 9", json.dumps(payload))
        self.assertIn("extraction_feedback", backend.calls[3]["payload"])

    def test_numeric_claims_cannot_be_transcribed_from_dates_or_wrong_signs(self):
        text = "On June 1, 2020, the amount was -$12.50 in the report."
        for value in ("2020", "12.50", "10"):
            row = Observation(window=0, quote=text, fact={"value": value})
            result, error = _check_observation(row, [{"offset": 0, "text": text}])
            self.assertIsNone(result)
            self.assertIn("disclosed sign", error)
        row = Observation(window=0, quote=text, fact={"value": "-12.50"})
        self.assertIsNone(_check_observation(row, [{"offset": 0, "text": text}])[1])

    def test_duplicate_url_and_source_failures(self):
        url = "https://filings.example/source.html"
        blocked = "https://filings.example/blocked.txt"
        calls = []

        def fetch(address):
            calls.append(address)
            return (403, b"") if address == blocked else (200, b"<p>Original source</p>")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "local.md").write_text("# Original local source", encoding="utf-8")
            (root / "other.pdf").write_bytes(b"unsupported")
            catalog = {
                "a": {"url": url}, "b": {"url": url},
                "blocked": {"url": blocked}, "missing": {"path": "missing.txt"},
                "unsupported": {"path": "other.pdf"}, "local": {"path": "local.md"},
            }
            docs, manifest = resolve(catalog, catalog, root, fetch)
        self.assertEqual(calls, [url, blocked])
        self.assertEqual(docs["a"].text, docs["b"].text)
        self.assertEqual(docs["local"].text, "# Original local source")
        self.assertEqual(manifest["blocked"]["status"], "ACCESS_DENIED")
        self.assertEqual(manifest["missing"]["status"], "NOT_FOUND")
        self.assertEqual(manifest["unsupported"]["status"], "UNSUPPORTED_FORMAT")

    def test_planned_calculation_has_rules_and_uncertified_upstream(self):
        source = Path("examples/planning")
        report = (source / "report.md").read_text(encoding="utf-8")
        answers = json.loads((source / "mock.json").read_bytes())
        policy = Policy(mode="real-report", version=7, tasks={"decision": {"required": ["T6"]}})
        _, audit, _ = run_report_review(
            report, policy, {}, ScriptedBackend(answers), inputs_only=True,
        )
        mapping = audit["verification_inputs"]["claim_inputs"]
        premium = mapping["premium"]
        self.assertEqual(premium["external_evidence"]["status"], "NOT_APPLICABLE")
        formula = premium["financial_rules"]["formula"]
        self.assertEqual(formula["id"], "premium")
        self.assertEqual(formula["input_requirements"]["unaffected_price"]["time"], "instant")
        self.assertEqual({edge["certification_status"] for edge in premium["upstream_claims"]}, {"not_run"})
        self.assertEqual(premium["upstream_claims"][0]["certification_ref"]["report_version"], 7)
        self.assertEqual(mapping["offer"]["external_evidence"]["status"], "UNCONFIRMED")
        self.assertEqual(mapping["synergies"]["external_evidence"]["status"], "NOT_APPLICABLE")
        self.assertEqual(mapping["synergies"]["financial_rules"]["scenario"]["status"], "UNCONFIRMED")
        self.assertEqual(mapping["pricing"]["financial_rules"]["method"]["status"], "UNCONFIRMED")
        self.assertEqual(mapping["decision"]["upstream_claims"][0]["upstream_id"], "pricing")
        self.assertEqual(
            mapping["decision"]["research_records_and_constraints"]["records"]["approval_record"]["status"],
            "missing",
        )

    def test_missing_dependency_is_mapped_even_after_planning_blocks(self):
        source = Path("examples/planning")
        report = (source / "report.md").read_text(encoding="utf-8")
        answers = json.loads((source / "mock.json").read_bytes())
        answers[0]["items"][-1]["depends"] = ["nonexistent"]
        answers[0]["items"][-1]["dependency_basis"] = {"nonexistent": "unconfirmed"}
        _, audit, _ = run_report_review(
            report, Policy(mode="real-report", extraction_rounds=0), {},
            ScriptedBackend(answers), inputs_only=True,
        )
        stage = audit["verification_inputs"]
        self.assertEqual(stage["status"], "REVIEW_REQUIRED")
        self.assertIn("dangling_dependency", {i["reason"] for i in stage["dependency_issues"]})
        edge = stage["claim_inputs"]["decision"]["upstream_claims"][0]
        self.assertEqual(edge["status"], "missing")
        self.assertIsNone(edge["certification_ref"])

    @unittest.skipUnless(os.getenv("XBRL_DIR"), "Requires pinned XBRL fixtures")
    def test_xbrl_maps_fasb_definition_and_inline_occurrences_without_a_model(self):
        url = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
        text = "Apple consolidated net income was USD 93736 million for 2023-10-01 through 2024-09-28."
        report = f"{text} [1]\nReferences\n[1] {url}"
        fact = dict(
            entity="Apple", concept="Net income", scope="consolidated", period="FY",
            start="2023-10-01", end="2024-09-28", value="93736", unit="money",
            currency="USD", scale="million",
        )
        item = dict(id="net_income", block=0, offset=0, text=text, kind="fact", fact=fact)
        backend = ScriptedBackend([{"items": [item]}, {"gaps": []}])
        _, audit, _ = run_report_review(
            report, Policy(mode="real-report", aliases={"Apple": "0000320193"}),
            {"filing": {"url": url, "filing": "aapl-20240928.htm"}},
            backend, inputs_only=True, xbrl_root=Path(os.environ["XBRL_DIR"]),
        )
        stage = audit["verification_inputs"]
        evidence, = stage["structured_evidence"].values()
        self.assertEqual(evidence["fact"]["value"], "93736")
        self.assertEqual(evidence["source_version"], "0000320193-24-000123")
        self.assertTrue(evidence["definition"])
        self.assertEqual(evidence["locator"]["kind"], "inline_xbrl")
        self.assertTrue(evidence["locator"]["occurrences"][0]["id"])
        self.assertEqual([c["format"] for c in backend.calls], ["Extraction", "CoverageReview"])

    def test_reported_values_and_dates_are_not_search_keys(self):
        request = {
            "concept": "offer_price", "entity": "3M",
            "event_time_basis": "$100 at the March 31, 2025 close",
            "reported": {"fact": {"value": "100", "end": "2025-03-31"}},
        }
        basis = search_basis(request)
        self.assertEqual(basis["entity"], "3M")
        self.assertNotIn("reported", basis)
        self.assertNotRegex(basis["event_time_basis"], r"\d")
