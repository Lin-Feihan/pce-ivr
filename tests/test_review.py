"""Synthetic, offline regression tests. Scripted replies are not model evaluations."""

import json
import unittest
from pathlib import Path

from pce.engine import REGISTRY
from pce.models import CertificationProfile, VerificationContext
from pce.review import Review, load_policy, review
from pce.semantic import MockBackend

TEXT = "A may buy B subject to approval."
FORECAST = json.loads(Path("examples/finance/claim.json").read_bytes())["evidence"][
    "E1"
]["text"]
BASIS = {"evidence": "E1", "quote": FORECAST, "offset": 0}
SPAN = {"evidence": "E1", "quote": TEXT, "offset": 0}


def reply(rel="support", span=SPAN):
    return {
        "relation": rel,
        "rationale": "Review approval condition",
        "citations": [span],
    }


def request(*rules):
    ctx = VerificationContext.model_validate_json(
        Path("examples/premium.json").read_bytes()
    )
    ctx.profiles = [CertificationProfile(name="pilot", required=list(rules))]
    ctx.evidence["E1"].text = TEXT if "F1" in rules else FORECAST
    ctx.claim.citations[0].quote = ctx.evidence["E1"].text
    if "F1" in rules:
        ctx.claim.facts = {}
        ctx.claim.bindings = {}
        ctx.claim.calculation = None
        ctx.claim.text = "A bought B."
    return ctx


def row(a):
    return a.history.attempts[-1].results[0]


def check(rule, **kw):
    return row(review(request(rule), Review(**kw)))


class Semantic(unittest.TestCase):
    def test_repair(self):
        ctx = request("F1")
        a = review(
            ctx,
            Review(anchors=["A", "B"]),
            MockBackend(reply("contradiction"), {"passage": SPAN}, reply()),
        )
        self.assertTrue(a.simulation)
        self.assertEqual(
            [t.decisions["pilot"].decision for t in a.history.attempts],
            ["REJECTED", "CERTIFIED"],
        )
        self.assertEqual(
            a.calls[1]["payload"]["context"]["feedback"], "Review approval condition"
        )
        self.assertEqual(a.calls[2]["payload"]["claim"]["text"], TEXT)
        self.assertEqual(a.calls[2]["payload"]["claim"]["version"], 1)
        self.assertEqual(a.calls[0]["payload"]["documents"], {"E1": TEXT})
        self.assertEqual(ctx.claim.text, "A bought B.")
        self.assertEqual(a.history.repairs[0].independent_evaluation, "PENDING")
        self.assertEqual(row(a).evidence_ids, ["E1"])
        self.assertFalse(REGISTRY["F1"].active)
        self.assertTrue(a.model_dump_json())

    def test_abstain(self):
        for resp in [
            reply("insufficient"),
            reply(span=dict(SPAN, offset=1)),
            dict(reply(), review=True),
            reply(span=dict(SPAN, evidence="other")),
        ]:
            a = review(request("F1"), Review(), MockBackend(resp))
            self.assertEqual(row(a).verdict, "UNRESOLVED")
            self.assertFalse(row(a).native_bool)
            self.assertFalse(a.history.repairs)

    def test_malformed(self):
        a = review(request("F1"), Review(), MockBackend({}))
        self.assertEqual(row(a).status, "SYSTEM_ERROR")
        self.assertEqual(a.history.final["pilot"].decision, "SUSPENDED")

    def test_bad_candidate(self):
        for response in [{}, {"passage": dict(SPAN, quote="A")}, {"passage": None}]:
            a = review(
                request("F1"),
                Review(anchors=["A", "B"]),
                MockBackend(reply("contradiction"), response),
            )
            self.assertFalse(a.history.repairs)
            self.assertEqual(row(a).verdict, "FAIL")

    def test_no_evidence(self):
        ctx = request("F1")
        ctx.evidence = {}
        a = review(ctx, Review(), MockBackend())
        self.assertFalse(a.calls)
        self.assertEqual(row(a).verdict, "UNRESOLVED")


FINANCE = load_policy(
    Path("examples/finance/policy.json"), Path("policies/finance.json")
).model_dump(mode="json", exclude_defaults=True)
METHOD = FINANCE["method"]
LIMIT = FINANCE["scenario"]["required"]["g"]
OBS = FINANCE["scenario"]["observed"]["g"]


class Finance(unittest.TestCase):
    def test_method(self):
        for change, want in [
            ({}, "PASS"),
            ({"right": {}}, "UNRESOLVED"),
            ({"right": {"tax": "pre"}}, "FAIL"),
            ({"allowed": ["growth"]}, "FAIL"),
            ({"require_unique": True, "components": ["x", "x"]}, "FAIL"),
        ]:
            self.assertEqual(check("C1", method=dict(METHOD, **change)).verdict, want)

    def test_constraints(self):
        for change, want in [
            ({}, "PASS"),
            ({"value": 10}, "PASS"),
            ({"value": 11}, "FAIL"),
            ({"disclosed": False}, "FAIL"),
            ({"kind": "fact"}, "FAIL"),
            ({"basis": None}, "UNRESOLVED"),
            ({"basis": dict(SPAN, offset=2)}, "UNRESOLVED"),
        ]:
            self.assertEqual(
                check(
                    "C3",
                    scenario={
                        "required": {"g": LIMIT},
                        "observed": {"g": dict(OBS, **change)},
                    },
                ).verdict,
                want,
            )

    def test_consistency(self):
        s = {
            "required": {"low": LIMIT, "high": LIMIT},
            "observed": {"low": OBS, "high": dict(OBS, value=4)},
            "ordered": [("low", "high")],
        }
        self.assertEqual(check("C3", scenario=s).code, "INCONSISTENT_SCENARIOS")
        self.assertEqual(
            check("C3", scenario={"required": {}, "observed": {}}).status, "N/A"
        )

    def test_source_review(self):
        s = {"required": {"g": dict(LIMIT, reviewed_basis=[])}, "observed": {"g": OBS}}
        self.assertEqual(check("C3", scenario=s).verdict, "UNRESOLVED")
        a = review(
            request("C3"),
            Review(scenario=s, semantic=["C3"]),
            MockBackend(reply(span=BASIS)),
        )
        self.assertEqual(row(a).verdict, "PASS")
        self.assertTrue(a.simulation)

    def test_semantic_gate(self):
        for rule in ["C1", "C3"]:
            p = Review(
                method=METHOD,
                scenario={"required": {"g": LIMIT}, "observed": {"g": OBS}},
                semantic=[rule],
            )
            self.assertTrue(review(request(rule), p).manual_review)
            a = review(request(rule), p, MockBackend(reply("contradiction", BASIS)))
            self.assertEqual(row(a).verdict, "FAIL")
            self.assertEqual(row(a).decision_method, "H")


class CodeTests(unittest.TestCase):
    def test_expressions(self):
        for expr, want in [
            ("(offer_price-unaffected_price)/unaffected_price", "PASS"),
            ("offer_price/unaffected_price", "FAIL"),
            ("offer_price/(offer_price-offer_price)", "FAIL"),
            ("foo()", "UNRESOLVED"),
            ("other", "UNRESOLVED"),
            ("x = 1", "UNRESOLVED"),
            (None, "UNRESOLVED"),
        ]:
            self.assertEqual(
                check("C5", code={"required": True, "source": expr}).verdict, want
            )
        self.assertEqual(check("C5", code={"required": False}).status, "N/A")

    def test_domain_and_equivalence(self):
        expr = {
            "required": True,
            "source": "(offer_price-unaffected_price)/unaffected_price",
        }
        ctx = request("C5")
        ctx.claim.facts["b"].value = "0"
        self.assertEqual(
            row(review(ctx, Review(code=expr))).code, "UNDEFINED_REFERENCE"
        )
        self.assertEqual(
            check(
                "C5",
                code=dict(
                    expr,
                    source="(offer_price-unaffected_price)/(unaffected_price+offer_price-offer_price)",
                ),
            ).code,
            "EQUIVALENCE_UNPROVEN",
        )

    def test_separate_code_and_result(self):
        a = review(
            request("C5", "C7.1"),
            Review(
                code={
                    "required": True,
                    "source": "(offer_price-unaffected_price)/unaffected_price",
                }
            ),
        )
        self.assertEqual(
            next(r for r in a.history.attempts[0].results if r.rule == "C5").verdict,
            "PASS",
        )
        self.assertNotEqual(
            a.history.attempts[0].decisions["pilot"].decision, "CERTIFIED"
        )


RECORDS = json.loads(Path("examples/records/policy.json").read_bytes())
TRACE = RECORDS["trace"]
EV, EV2 = TRACE["events"]
GATE = RECORDS["gate"]
AP = GATE["records"][0]
T = [EV["start"], EV["end"], EV2["start"], EV2["end"], GATE["as_of"]]


class Records(unittest.TestCase):
    def test_steps(self):
        for change, want in [
            ({}, "PASS"),
            ({"start": T[0]}, "FAIL"),
            ({"inputs": []}, "FAIL"),
            ({"tool": "wrong"}, "FAIL"),
            ({"version": 1}, "FAIL"),
        ]:
            p = Review(trace=dict(TRACE, events=[EV, dict(EV2, **change)]))
            self.assertEqual(
                row(review(request("T2"), p, external_records=("T2",))).verdict, want
            )
        self.assertEqual(check("T2", trace=TRACE).verdict, "UNRESOLVED")

    def test_approval(self):
        for change, want in [
            ({}, "PASS"),
            ({"scope": "other"}, "FAIL"),
            ({"version": 1}, "FAIL"),
            ({"actor": "unknown"}, "FAIL"),
            ({"expires": T[4]}, "FAIL"),
            ({"decision": "revoked"}, "FAIL"),
        ]:
            p = Review(gate=dict(GATE, records=[dict(AP, **change)]))
            self.assertEqual(
                row(review(request("T6"), p, external_records=("T6",))).verdict, want
            )
        self.assertEqual(check("T6", gate=GATE).verdict, "UNRESOLVED")

    def test_missing(self):
        for k in ["T2", "T6"]:
            self.assertEqual(check(k).status, "NOT_EVALUATED")
        self.assertEqual(
            check("T6", gate=dict(GATE, records=None, submission_required=True)).code,
            "MISSING_SUBMISSION",
        )
        self.assertEqual(
            check("T2", trace=dict(TRACE, events=[], complete=False)).verdict,
            "UNRESOLVED",
        )

    def test_cycle_and_revocation(self):
        plan = dict(
            TRACE,
            steps=dict(TRACE["steps"], read={"tool": "reader", "after": ["compute"]}),
        )
        self.assertEqual(check("T2", trace=plan).code, "INVALID_PLAN")
        gate = dict(GATE, records=[AP, dict(AP, time=T[4], decision="revoked")])
        self.assertEqual(check("T6", gate=gate).code, "INVALID_APPROVAL")
        self.assertEqual(
            check("T6", gate=dict(GATE, authorized=None)).code, "AUTHORITY_UNKNOWN"
        )

    def test_reapproval(self):
        a = review(
            request("F1", "T6"),
            Review(gate=GATE, anchors=["A", "B"]),
            MockBackend(reply("contradiction"), {"passage": SPAN}, reply()),
            external_records=("T6",),
        )
        self.assertEqual(a.history.stop_reason, "REGRESSION_REVIEW")
        self.assertEqual(a.history.final["pilot"].decision, "REJECTED")
