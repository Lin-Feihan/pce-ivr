"""Regression coverage for report intake, verification and rollback."""

import unittest
from copy import deepcopy
from types import SimpleNamespace

from test_pipeline import process, sample, simple, transaction

from pce.extraction import ScriptedBackend
from pce.pipeline import run_report_review
from pce.revision import rewrite
from pce.routing import Policy, Task


class Repair(unittest.TestCase):
    def test_excerpt(self):
        for free in (False, True):
            x, p, s, replies = transaction()
            doc = s["E1"]["fixture"]
            quote = doc["text"]
            doc["text"] = "Intro. " + quote + " End."
            ref = x[0]["references"][0]
            ref["offset"] = 7
            basis = replies[1]["passage"]
            basis["offset"] = 7
            for j in (0, 2):
                replies[j]["citations"] = [basis]
            if free:
                p["tasks"]["sale"]["rewrite"] = True
                replies[1] = {"text": quote, "basis": basis}
            text, _, gate = process(x, p, s, *replies)
            self.assertEqual(text, quote)
            self.assertEqual(gate["decision"], "AUTHORIZED")

    def test_latest_judgment_and_exact_span(self):
        from pce.models import Claim

        ctx = SimpleNamespace(
            claim=Claim(id="t", text="A bought B.", extraction="test")
        )
        task = Task(review={"anchors": ["A", "B"]})
        row = SimpleNamespace(feedback="conditions")
        basis = {"evidence": "E", "offset": 2, "quote": "A may buy B."}
        calls = [
            {
                "task": "F1",
                "payload": {"documents": {"E": doc}},
                "response": {"citations": [basis]},
            }
            for doc in ("old", "# A may buy B. End")
        ]
        for offset, ok in ((2, True), (1, False)):
            basis["offset"] = offset
            backend = ScriptedBackend([{"text": basis["quote"], "basis": basis}])
            self.assertEqual(bool(rewrite(ctx, task, backend, calls, row)), ok)

    def test_direction(self):
        for verb in (
            "fell",
            "declined",
            "dropped",
            "decreased",
            "rose",
            "grew",
            "increased",
            "never fell",
            "fell then rose",
        ):
            up = verb in ("rose", "grew", "increased")
            x, p, s = simple()
            x[0]["text"] = f"Sales {verb} 5%."
            f = x[0]["fact"]
            f.update(
                value="5" if up else "-5",
                direction="increase" if up else "decrease",
                concept="sales_change",
                unit="percent",
                currency=None,
            )
            s["E1"]["fixture"]["facts"]["a"] = dict(
                f, value="-6" if up else "6", direction="decrease" if up else "increase"
            )
            text, _, g = process(x, p, s)
            if " " in verb:
                self.assertEqual(text, x[0]["text"])
                self.assertEqual(g["decision"], "WITHHELD")
            else:
                self.assertEqual(text, "Sales fell 6%." if up else "Sales rose 6%.")
                self.assertEqual(g["decision"], "AUTHORIZED")

    def test_scale_alias(self):
        x, p, s = simple()
        p["aliases"] = {"A": "Issuer A"}
        x[0]["text"] = "A revenue USD 100 million."
        x[0]["fact"].update(
            entity="A", concept="revenue", unit="money", scale="million"
        )
        s["E1"]["fixture"]["facts"]["a"].update(
            concept="revenue", unit="money", scale="billion"
        )
        text, a, _ = process(x, p, s)
        self.assertIn("100 billion", text)
        self.assertEqual(a["edits"][0]["trigger"]["code"], "SCALE_MISMATCH")

    def test_rollback(self):
        for regression in (True, False):
            x, p, s = simple("90")
            y, q, _, answers = transaction()
            y[0].update(block=1, references=[{"evidence": "E1"}])
            p["tasks"].update(q["tasks"])
            s["E1"]["fixture"]["text"] = answers[1]["passage"]["quote"]
            fail, patch, ok = answers
            if regression:
                y.append(dict(y[0], id="other", block=2, text="B awaits approval."))
                script = [fail, ok, fail, ok, patch, ok, fail]
            else:
                script = [fail, fail, patch, dict(ok, relation="insufficient")]
            text, a, g = process(x + y, p, s, *script)
            issue = "REGRESSION_REVIEW" if regression else "UNCONFIRMED_REVISION"
            self.assertIn(issue, a["issues"])
            self.assertEqual(g["decision"], "WITHHELD")
            self.assertIn("USD 100 per share.\nA bought B.", text)
            self.assertEqual(g["report_version"], 1)
            self.assertEqual(a["rounds"][-1]["version"], 1)
            self.assertEqual([e["claim"] for e in a["edits"]], ["a"])
            self.assertEqual(a["discarded_edits"][0]["claim"], "sale")


class RealReport(unittest.TestCase):
    def test_number_coverage(self):
        x, _, s = simple()
        report = x[0]["text"] + " [1]\n2.1 Overview\nForm 10-K 0001234567-24-123456\n"
        for extra in (
            "",
            "3. Revenue $77 million",
            "4.5 million shares",
            "A acquired B.",
        ):
            backend = ScriptedBackend(
                [
                    {"items": x, "skipped": {"3": "footer"} if extra else {}},
                    {"gaps": []},
                ]
            )
            _, a, g = run_report_review(
                report + extra, Policy(mode="real-report"), s, backend
            )
            self.assertEqual(g["decision"], "WITHHELD" if extra else "AUTHORIZED")
            self.assertEqual(bool(a["coverage_gaps"]), bool(extra))
            if extra:
                self.assertEqual(a["rounds"], [])
            else:
                self.assertIn("F2", a["rounds"][0]["checks"]["a"]["executed"])
        self.assertEqual(process(x, {}, s, text=report)[2]["decision"], "WITHHELD")

    def test_metadata_cannot_supply_a_fact_or_hide_an_amount(self):
        x, _, s = simple()
        x[0]["text"] = "100. Offer USD 100 per share [100]."
        _, _, g = process(x, {"mode": "real-report"}, s)
        self.assertEqual(g["decision"], "AUTHORIZED")
        report = x[0]["text"] + " Additional consideration: $12 million."
        _, a, g = process(x, {"mode": "real-report"}, s, text=report)
        self.assertEqual(g["decision"], "WITHHELD")
        self.assertEqual(a["coverage_gaps"][0]["text"], "12")
        x[0]["text"] = "Offer [100]."
        _, a, g = process(x, {"mode": "real-report"}, s)
        self.assertIn("number:a", a["issues"])
        self.assertEqual(g["decision"], "WITHHELD")

    def test_normalization_cannot_replace_an_explicit_formula(self):
        x, p, s = sample()
        p["mode"] = "real-report"
        x[2]["text"] = x[2]["text"].replace("/unaffected_price", "/offer_price")
        _, a, g = process(x, p, s)
        self.assertEqual(g["decision"], "WITHHELD")
        self.assertEqual(a["coverage_gaps"][0]["reason"], "formula_conflict")

    def test_dynamic_calculation(self):
        x, p, s = sample()
        templates = {"formula:premium": p["tasks"]["premium"]}
        for item in x[:2]:
            role = item["fact"]["concept"]
            templates["concept:" + role] = p["tasks"][item["id"]]
            item["id"] = "new_" + role
            x[2]["inputs"][role] = item["id"]
        x[2].update(id="new_result", text="Premium relative to unaffected price: 25%.")
        policy = {"mode": "real-report", "templates": templates}
        text, a, g = process(x, policy, s)
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertIn("11.11%", text)
        self.assertTrue(
            {"C1", "C2", "C4", "C6", "C7", "T4.1"} <= set(a["plan"]["new_result"])
        )
        x[2]["observed"] = "(offer_price-unaffected_price)/offer_price"
        self.assertEqual(process(x, policy, s)[2]["decision"], "WITHHELD")

    def test_ambiguous_and_forecast(self):
        x, _, s = simple()
        fields = s["E1"]["fixture"]["facts"]
        fields["another"] = deepcopy(fields["a"])
        x[0]["fact"]["kind"] = "forecast"
        _, a, g = process(x, {"mode": "real-report"}, s)
        self.assertEqual(a["binding_issues"]["a"], "AMBIGUOUS_FACT_BINDING")
        self.assertIn("C3", a["plan"]["a"])
        reasons = a["rounds"][0]["checks"]["a"]["unverified"]
        self.assertIn("SCENARIO_REQUIRED", {r["code"] for r in reasons})
        self.assertNotEqual(g["decision"], "AUTHORIZED")

    def test_no_invented_method_or_input_lineage(self):
        x, _, s = sample()
        _, a, g = process(x, {"mode": "real-report"}, s)
        check = a["rounds"][0]["checks"]["premium"]
        self.assertIn("C4", check["executed"])
        codes = {r["code"] for r in check["unverified"]}
        self.assertIn("METHOD_POLICY_REQUIRED", codes)
        self.assertIn("MISSING_INPUT_VERSION", codes)
        self.assertEqual(g["decision"], "WITHHELD")
