"""Python span checks are tested without a model. Scripted cases test orchestration only."""

import unittest

from test_pipeline import simple, transaction

from pce.coverage import diagnose
from pce.extraction import Extraction, ScriptedBackend
from pce.pipeline import run_report_review
from pce.routing import Policy


def item(text, **fields):
    return dict(
        {"id": "deal", "kind": "transaction", "block": 0, "offset": 0, "text": text},
        **fields,
    )


def check(report, *items, skipped=None):
    return diagnose(
        report.splitlines(keepends=True),
        Extraction(items=list(items), skipped=skipped or {}),
        Policy(),
    )[2]


def finding(text, **fields):
    return {
        "gaps": [
            dict(
                {
                    "block": 0,
                    "offset": 0,
                    "text": text,
                    "missing": "Second assertion absent",
                    "reason": "Only one event extracted",
                    "suggestion": "Add a separate event with its dependency.",
                },
                **fields,
            )
        ]
    }


PASS = {"gaps": []}
SALE = "The sale is subject to regulatory and shareholder approval."
PART = "subject to regulatory"
REST = "shareholder approval"


class ConditionScope(unittest.TestCase):
    def test_partial_approval(self):
        for text, partial, missing in [
            (SALE, PART, REST),
            (
                "Closing is contingent upon board consent and lender clearance.",
                "contingent upon board consent",
                "lender clearance",
            ),
            (
                "Closing is pending approval from shareholders.",
                "pending approval",
                "from shareholders",
            ),
        ]:
            with self.subTest(text=text):
                (gap,) = check(text, item(text, conditions=[partial]))
                self.assertEqual(
                    (gap["offset"], gap["text"]), (text.index(missing), missing)
                )

    def test_dangling_connector(self):
        (gap,) = check(SALE, item(SALE, conditions=[PART + " and"]))
        self.assertEqual(gap["reason"], "truncated_condition")

    def test_whole_condition(self):
        self.assertFalse(check(SALE, item(SALE, conditions=[PART + " and " + REST])))

    def test_split_fields(self):
        self.assertFalse(check(SALE, item(SALE, conditions=[PART, REST])))

    def test_split_claims(self):
        first = SALE.split(" and ")[0]
        second = item(REST, id="other", offset=SALE.index(REST), conditions=[REST])
        self.assertFalse(check(SALE, item(first, conditions=[PART]), second))


class Revalidation(unittest.TestCase):
    def run_patch(self, patch, review=PASS):
        gap = finding(REST, claim="deal", offset=SALE.index(REST), missing=REST)
        initial = item(SALE, conditions=[PART])
        script = [{"items": [initial]}, gap, {"items": [patch]}, review]
        _, audit, gate = run_report_review(SALE, Policy(), {}, ScriptedBackend(script))
        if audit["coverage_gaps"]:
            self.assertEqual(gate["decision"], "WITHHELD")
            self.assertFalse(audit["rounds"])
        return audit

    def test_irrelevant_kind(self):
        a = self.run_patch(item(SALE, kind="judgment"))
        self.assertEqual(a["coverage_status"], "REVIEW_REQUIRED")
        self.assertEqual({g["method"] for g in a["coverage_gaps"]}, {"Python", "LLM"})

    def test_empty_findings_do_not_clear_partial_patch(self):
        a = self.run_patch(item(SALE, conditions=[PART + " and"]))
        self.assertEqual(a["coverage_status"], "REVIEW_REQUIRED")
        self.assertTrue(any(g["method"] == "LLM" for g in a["coverage_gaps"]))

    def test_restored_scope(self):
        for conditions in ([PART, REST], [PART + " and " + REST]):
            a = self.run_patch(item(SALE, conditions=conditions))
            self.assertEqual(a["coverage_status"], "PASS")
            self.assertTrue(
                all(
                    g["status"] == "resolved" for g in a["extraction_rounds"][0]["gaps"]
                )
            )

    def test_semantic_confirmation_requires_specific_change(self):
        text = "Management envisages a sale."
        gap = finding(
            text, claim="deal", missing="Forward-looking assessment", field="analysis"
        )
        decision = {
            "gap_index": 0,
            "resolved": True,
            "field": "analysis",
            "reason": "Explicit forecast in analysis.",
        }
        approved = {"gaps": [], "resolutions": [decision]}
        patch = item(text, analysis="Management considers a future sale possible.")
        for change, reply, expected in [
            (patch, PASS, "REVIEW_REQUIRED"),
            (item(text, kind="judgment"), approved, "REVIEW_REQUIRED"),
            (
                item(text, kind="judgment"),
                {"gaps": [], "resolutions": [dict(decision, field="kind")]},
                "REVIEW_REQUIRED",
            ),
            (
                patch,
                {"gaps": [], "resolutions": [dict(decision, resolved=False)]},
                "REVIEW_REQUIRED",
            ),
            (patch, approved, "PASS"),
        ]:
            script = [{"items": [item(text)]}, gap, {"items": [change]}, reply]
            _, a, _ = run_report_review(text, Policy(), {}, ScriptedBackend(script))
            payload = a["calls"][3]["payload"]
            self.assertEqual(
                payload["prior_gaps"][0]["missing"], gap["gaps"][0]["missing"]
            )
            self.assertIn("patch", payload)
            self.assertIn("before", payload)
            self.assertEqual(a["coverage_status"], expected)

    def test_each_semantic_gap_requires_its_own_confirmation(self):
        text = "The committee expects a sale."
        first = finding(text, claim="deal", missing="Outlook", field="analysis")
        first["gaps"] += finding(
            text, claim="deal", missing="Classification", field="kind"
        )["gaps"]
        patch = item(text, kind="forecast", analysis="Possible future sale")
        reply = {
            "gaps": [],
            "resolutions": [
                {
                    "gap_index": 0,
                    "field": "analysis",
                    "resolved": True,
                    "reason": "Outlook restored.",
                }
            ],
        }
        script = [{"items": [item(text)]}, first, {"items": [patch]}, reply]
        _, a, g = run_report_review(text, Policy(), {}, ScriptedBackend(script))
        self.assertEqual(
            [gap["missing"] for gap in a["coverage_gaps"]], ["Classification"]
        )
        self.assertEqual(g["decision"], "WITHHELD")

    def test_missing_response_preserves_prior_gap(self):
        text = "The committee expects a sale."
        script = [
            {"items": [item(text)]},
            finding(text, claim="deal"),
            {"items": [item(text, kind="forecast")]},
        ]
        _, a, g = run_report_review(text, Policy(), {}, ScriptedBackend(script))
        self.assertEqual(a["coverage_gaps"][0]["status"], "open")
        self.assertEqual(g["decision"], "WITHHELD")


class PythonCoverage(unittest.TestCase):
    def test_whole_block(self):
        gaps = check("A signed.\nB withdrew.", item("A signed."))
        self.assertEqual((gaps[0]["block"], gaps[0]["text"]), (1, "B withdrew."))
        self.assertEqual(gaps[0]["method"], "Python")

    def test_conditions_even_with_verbatim_text(self):
        text = "A may buy B for up to $5 billion, subject to regulatory approval."
        fact = {"value": "5", "currency": "USD", "unit": "money", "scale": "billion"}
        x = item(text, fact=fact, conditions=["may"])
        gaps = check(text, x)
        self.assertEqual([g["text"] for g in gaps], ["up to", "subject to"])
        self.assertTrue(all(g["claim"] == "deal" for g in gaps))
        x["conditions"] += ["up to", "subject to regulatory approval"]
        self.assertFalse(check(text, x))

    def test_clipped_approval(self):
        text = "The sale is subject to board approval."
        gaps = check(text, item("The sale"))
        self.assertIn("uncovered_qualifier", {g["reason"] for g in gaps})
        self.assertTrue(check(text, item(text, conditions=["subject to"])))

    def test_negation_and_uncertainty(self):
        for phrase in (
            "not",
            "may",
            "expected to",
            "non-binding",
            "excluding",
            "contingent upon financing",
            "at least",
            "no more than",
            "pending approval",
            "approximately",
        ):
            with self.subTest(phrase=phrase):
                text = f"Terms are {phrase} final."
                self.assertEqual(
                    check(text, item(text))[0]["reason"], "missing_condition"
                )
                self.assertFalse(check(text, item(text, conditions=[phrase])))

    def test_second_fact_and_valid_split(self):
        a, b = "A may sign", "B did not consent."
        report = a + ", but " + b
        first = item(a, conditions=["may"])
        second = item(b, id="b", offset=report.index(b), conditions=["not"])
        self.assertIn("uncovered_fragment", {g["reason"] for g in check(report, first)})
        self.assertFalse(check(report, first, second))
        self.assertFalse(check("A signed in May.", item("A signed in May.")))

    def test_same_marker_in_different_claims(self):
        report = "A may sign and B may withdraw."
        gaps = check(
            report,
            item("A may sign", conditions=["may"]),
            item("B may withdraw.", id="b", offset=report.index("B")),
        )
        self.assertEqual([g["claim"] for g in gaps], ["b"])

    def test_duplicate_and_new_detail(self):
        x = simple()[0][0]
        text = x["text"] + "\n" + x["text"]
        self.assertFalse(check(text, x, skipped={"1": "duplicate"}))
        self.assertTrue(
            check(text + " Pending approval.", x, skipped={"1": "duplicate"})
        )


class ScriptedCoverage(unittest.TestCase):
    def test_unchanged_semantic_gap_cannot_disappear(self):
        x, p, sources = simple()
        report = x[0]["text"]
        script = [{"items": x}, finding(report, claim="a"), {"items": []}, PASS]
        _, audit, gate = run_report_review(
            report, Policy(**p), sources, ScriptedBackend(script)
        )
        self.assertEqual(gate["decision"], "WITHHELD")
        self.assertEqual(audit["coverage_gaps"][0]["method"], "LLM")
        self.assertFalse(audit["rounds"])

    def test_bound_and_approval_repaired_together(self):
        text = "Company A may acquire Company B for up to $5 billion, subject to regulatory approval."
        first = item(
            text,
            fact={"value": "5", "currency": "USD", "scale": "billion", "unit": "money"},
            conditions=["may"],
        )
        fixed = item(
            text, conditions=["may", "up to", "subject to regulatory approval"]
        )
        script = [{"items": [first]}, PASS, {"items": [fixed]}, PASS]
        _, audit, gate = run_report_review(text, Policy(), {}, ScriptedBackend(script))
        self.assertEqual(
            [g["text"] for g in audit["calls"][2]["payload"]["feedback"]],
            ["up to", "subject to"],
        )
        self.assertEqual(audit["coverage_status"], "PASS")
        self.assertEqual(audit["extraction"]["items"][0]["fact"]["value"], "5")
        self.assertIn("F1", audit["plan"]["deal"])
        self.assertNotEqual(gate["decision"], "AUTHORIZED")

    def test_repair_before_f1(self):
        x, p, sources, replies = transaction()
        report = sources["E1"]["fixture"]["text"]
        initial = dict(x[0], text="A may buy B", conditions=["may"])
        fixed = dict(initial, text=report, conditions=["may", "subject to approval"])
        backend = ScriptedBackend(
            [{"items": [initial]}, PASS, {"items": [fixed]}, PASS, replies[2]]
        )
        text, a, gate = run_report_review(report, Policy(**p), sources, backend)
        self.assertEqual(text, report)
        self.assertEqual(gate["decision"], "AUTHORIZED")
        self.assertEqual(
            [c["format"] for c in a["calls"]],
            [
                "Extraction",
                "CoverageReview",
                "Extraction",
                "CoverageReview",
                "Judgment",
            ],
        )
        self.assertEqual(
            a["calls"][-1]["payload"]["claim"]["conditions"], fixed["conditions"]
        )
        self.assertEqual(a["calls"][2]["payload"]["feedback"][0]["text"], "subject to")
        self.assertEqual(a["extraction_rounds"][0]["gaps"][0]["status"], "resolved")
        self.assertFalse(a["edits"])
        self.assertFalse(a["coverage_gaps"])

    def test_semantic_only_skipped_assertion(self):
        x, _, sources = simple()
        extra = "The board dissented."
        report = x[0]["text"] + "\n" + extra
        batch = {"items": x, "skipped": {"1": "transition"}}
        backend = ScriptedBackend(
            [
                batch,
                finding(extra, block=1),
                {"items": [item(extra, block=1, depends=["a"])]},
                PASS,
            ]
        )
        _, a, _ = run_report_review(
            report, Policy(mode="real-report"), sources, backend
        )
        self.assertEqual(
            [g["method"] for g in a["extraction_rounds"][0]["gaps"]], ["LLM"]
        )
        self.assertEqual(
            a["calls"][1]["payload"]["extraction"]["skipped"], batch["skipped"]
        )
        self.assertEqual(a["coverage_status"], "PASS")
        self.assertFalse(a["extraction"]["skipped"])
        self.assertEqual(a["rounds"][0]["checks"]["deal"]["input_versions"], {"a": 0})
        self.assertIn("F2", a["plan"]["a"])

    def test_two_failed_patches(self):
        report = "B did not sign."
        batch = {"items": [item(report)]}
        for mode in ("strict", "real-report"):
            backend = ScriptedBackend([batch, PASS] * 3 + [{"items": []}, PASS])
            text, a, g = run_report_review(report, Policy(mode=mode), {}, backend)
            self.assertEqual(text, report)
            self.assertEqual(len(a["extraction_rounds"]), 3)
            self.assertEqual(len(a["calls"]), 6)
            self.assertEqual(a["stop"], "REVIEW_REQUIRED")
            self.assertEqual(a["coverage_gaps"][0]["status"], "open")
            self.assertFalse(a["rounds"])
            self.assertEqual(g["decision"], "WITHHELD")

    def test_no_review_invalid_schema_and_fabricated_locations(self):
        x, p, s = simple()
        report = x[0]["text"]
        for responses, status in [
            ([], "NOT_RUN"),
            ([None], "INVALID_RESPONSE"),
            ([{}], "INVALID_RESPONSE"),
            ([finding("fabricated")], "INVALID_LOCATION"),
            ([finding(report, offset=1)], "INVALID_LOCATION"),
            ([finding(report, block=1)], "INVALID_LOCATION"),
            ([finding(report, claim="ghost")], "INVALID_CLAIM"),
        ]:
            with self.subTest(responses=responses):
                _, a, g = run_report_review(
                    report, Policy(**p), s, ScriptedBackend([{"items": x}, *responses])
                )
                self.assertEqual(a["extraction_rounds"][0]["semantic"], status)
                self.assertEqual(a["coverage_status"], "REVIEW_REQUIRED")
                self.assertEqual(g["decision"], "WITHHELD")
                self.assertFalse(a["plan"])

    def test_missing_recheck(self):
        text = "A may sign."
        script = [
            {"items": [item(text)]},
            PASS,
            {"items": [item(text, conditions=["may"])]},
        ]
        _, a, g = run_report_review(text, Policy(), {}, ScriptedBackend(script))
        self.assertEqual(a["extraction_rounds"][-1]["semantic"], "NOT_RUN")
        self.assertFalse(a["rounds"])
        self.assertEqual(g["decision"], "WITHHELD")
