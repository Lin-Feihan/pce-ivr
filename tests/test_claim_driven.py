import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pce.extraction import ScriptedBackend
from pce.pipeline import run_report_review
from pce.routing import Policy


class ClaimDriven(unittest.TestCase):
    def run_case(self, reported, configured, *, source="unique", discussion=False):
        example = Path("examples/claim-driven")
        ms = json.loads((example / "mock.json").read_bytes())
        claims = ms[0]["items"][:6 if discussion else 3]
        valid_date = "2026-01-08"
        wrong_date = "2026-01-12"
        offer_date = "2026-01-09"
        date = valid_date if reported else wrong_date
        price = "90" if reported else "80"
        result = "11.11" if reported else "25.00"
        claims[0].update(text=f"Bidder offers USD 100 per share for Target Corp under the {offer_date} agreement.")
        claims[0]["fact"].update(entity="Target Corp", end=offer_date, value="100")
        claims[1].update(text=f"The unaffected closing price on {date} was USD {price} per share.")
        claims[1]["fact"].update(entity="Target Corp", end=date, value=price)
        claims[2].update(text=f"The acquisition premium was therefore {result}%.")
        claims[2]["fact"].update(value=result)
        report = "\n".join(c["text"] + (" [proxy1]" if i < 2 else "") for i, c in enumerate(claims))
        policy = Policy.model_validate({
            "mode": "real-report",
            "reference_price_basis": "last_trading_day_before_announcement",
            "templates": {"formula:premium": {"baseline": valid_date if configured else wrong_date}},
        })
        text = (
            "Target Corp proxy\n"
            f"At the meeting our shareholders will vote on the merger agreement that we entered into on {offer_date} and each share of our common stock will be converted into the right to receive $100 per share in cash.\n"
            f"The closing sale price of our common stock on {valid_date}, which was the last trading day before the announcement of the acquisition of Target Corp, was $90 per share.\n"
            f"On {wrong_date} before filing this proxy, the closing price for our common stock was $80 per share.\n"
        )
        if source == "ambiguous":
            text += f"The closing sale price of our common stock on {valid_date}, which was the last trading day before the announcement of the acquisition of Target Corp, was $89 per share.\n"
        if source == "insufficient":
            text = text.replace("last trading day before", "day after")
        backend = ScriptedBackend([{"items": claims}, {"gaps": []}, {"observations": []}, {"observations": []}])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            if source != "missing":
                (root / "proxy.txt").write_text(text, encoding="utf-8")
            return run_report_review(
                report, policy, {"proxy1": {"path": "proxy.txt", "metadata": {"kind": "DEFM14A"}}},
                backend, claim_driven=True, root=root,
            )

    def test_correct_and_incorrect_report_with_correct_configuration(self):
        for reported in (True, False):
            with self.subTest(reported=reported):
                final, audit, gate = self.run_case(reported, True)
                self.assertIn("11.11%", final)
                self.assertEqual(gate["decision"], "AUTHORIZED")
                self.assertEqual(len(audit["edits"]), 0 if reported else 2)

    def test_wrong_configuration_with_correct_or_wrong_report(self):
        for reported in (True, False):
            with self.subTest(reported=reported):
                final, audit, gate = self.run_case(reported, False)
                basis = audit["rounds"][0]["checks"]["premium"]["C2_baseline"]
                self.assertEqual(basis["status"], "CONFIGURATION_CONFLICT")
                self.assertNotEqual(basis["configured"], basis["source_date"])
                self.assertIn("C2_BASELINE_CONFIGURATION_CONFLICT:premium", gate["blockers"])
                self.assertIn("11.11%", final)
                self.assertEqual(gate["decision"], "WITHHELD")

    def test_unavailable_ambiguous_and_insufficient_sources(self):
        for material in ("missing", "ambiguous", "insufficient"):
            with self.subTest(material=material):
                final, audit, gate = self.run_case(False, False, source=material)
                basis = audit["verification_inputs"]["baseline_comparison"]["premium"]
                self.assertIsNone(basis["source_date"])
                self.assertFalse(audit["edits"])
                self.assertNotEqual(gate["decision"], "AUTHORIZED")
                self.assertIn("25.00%", final)

    def test_revalidation_and_no_mechanical_recommendation_edit(self):
        final, audit, gate = self.run_case(False, False, discussion=True)
        self.assertEqual([(e["claim"], e["trigger"]["rule"]) for e in audit["edits"]], [("baseline", "F5"), ("premium", "C7")])
        for i, expected in enumerate(("DEPENDENCY", "VALUE_MISMATCH", "OK")):
            rows = audit["rounds"][i]["checks"]["premium"]["history"]["attempts"][0]["results"]
            self.assertIn(expected, {r["code"] for r in rows if r["rule"] == "C7"})
        final_checks = audit["rounds"][-1]["checks"]
        self.assertEqual(final_checks["pricing"]["input_versions"]["premium"], 1)
        self.assertIn("decision", final_checks)
        self.assertIn("We recommend approving the acquisition.", final)
        self.assertIn("analysis policy required", final)
        self.assertEqual(gate["decision"], "WITHHELD")
