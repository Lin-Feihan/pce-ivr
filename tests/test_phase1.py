"""Offline tests, including dependency failures and adversarial repair candidates."""

import unittest as u
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from pce.calc import expression
from pce.engine import certify, expand, repair
from pce.facts import compare, number
from pce.models import (
    CertificationProfile,
    FinancialFact,
    Precision,
    VerificationContext,
    VerificationHistory,
)
from samples import CASES, build


def row(h, k, i=0, target=None):
    return next(
        x
        for x in h.attempts[i].results
        if x.rule == k and (target is None or x.target == target)
    )


def run(ctx, *rules):
    if rules:
        ctx.profiles = [CertificationProfile(name="test", required=list(rules))]
    h = certify(ctx)
    assert not any(r.status == "SYSTEM_ERROR" for a in h.attempts for r in a.results)
    return h


class TestCases(u.TestCase):
    def test_all(self):
        expected = [
            "CERTIFIED",
            "CERTIFIED",
            "CERTIFIED",
            "REJECTED",
            "UNRESOLVED",
            "CERTIFIED",
            "REJECTED",
            "REJECTED",
        ]
        for name, want in zip(CASES, expected, strict=True):
            with self.subTest(case=name):
                ctx = VerificationContext.model_validate_json(
                    Path("examples", name + ".json").read_bytes()
                )
                before = ctx.model_dump_json()
                h = run(ctx)
                self.assertEqual(next(iter(h.final.values())).decision, want)
                self.assertEqual(before, ctx.model_dump_json())
                self.assertEqual(
                    h, VerificationHistory.model_validate_json(h.model_dump_json())
                )
                self.assertEqual(h.request.evidence, ctx.evidence)
                for r, a in zip(h.repairs, h.attempts[1:], strict=True):
                    self.assertEqual(r.candidate, a.claim)
                    self.assertEqual(r.independent_evaluation, "PENDING")
                    self.assertEqual(a.claim.text, ctx.claim.text)
                    self.assertTrue(r.affected_claims)

    def test_sign(self):
        h = run(build("sign"))
        self.assertEqual(row(h, "F2").code, "DIRECTION_MISMATCH")
        self.assertFalse(row(h, "F2").native_bool)
        self.assertTrue(row(h, "F2", 1).native_bool)
        self.assertEqual(h.repairs[0].candidate.facts["a"].direction, "increase")

    def test_scale(self):
        self.assertEqual(row(run(build("unit-good")), "F6").verdict, "PASS")
        h = run(build("unit-bad"))
        self.assertEqual(row(h, "F6").verdict, "FAIL")
        self.assertEqual(row(h, "F2").root, ["F6:a"])
        self.assertEqual(row(h, "F2", 1).verdict, "PASS")

    def test_period(self):
        for case, want in [("period-misuse", "FAIL"), ("period-unknown", "UNRESOLVED")]:
            h = run(build(case))
            self.assertEqual(row(h, "F5").verdict, want)
            self.assertEqual(row(h, "F2").status, "BLOCKED")

    def test_premium(self):
        h = run(build("premium"))
        self.assertEqual(row(h, "C7").expected, "20")
        self.assertEqual(row(h, "C7").verdict, "FAIL")
        self.assertEqual(row(h, "C4", 1).verdict, "UNRESOLVED")
        self.assertEqual(h.final["full_calculation_phase1"].decision, "UNRESOLVED")
        self.assertEqual(h.final["numerical"].decision, "CERTIFIED")

    def test_wrong_input(self):
        h = run(build("wrong-input"))
        self.assertEqual(
            row(h, "C2", target="unaffected_price").code, "WRONG_BASELINE_DATE"
        )
        self.assertEqual(row(h, "C7.1").verdict, "PASS")
        self.assertEqual(row(h, "C7").status, "BLOCKED")
        self.assertEqual(h.final["numerical"].decision, "REJECTED")

    def test_cutoff(self):
        h = run(build("cutoff"))
        self.assertEqual(row(h, "T5.1").code, "AFTER_CUTOFF")
        self.assertEqual(h.repair_rounds, 0)

    def test_timezone(self):
        ctx = build("cutoff")
        for d, w in [
            ("2026-01-31T18:59:59-05:00", "PASS"),
            ("2026-01-31T19:00:00-05:00", "FAIL"),
            ("2026-01-31", "UNRESOLVED"),
        ]:
            ctx.evidence["E1"].published = datetime.fromisoformat(d)
            self.assertEqual(row(run(ctx), "T5.1").verdict, w)

    def test_trace(self):
        ctx = build("cutoff")
        ctx.check_http = True
        e = ctx.evidence["E1"]
        e.http_status = 403
        e.url = "https://example.invalid"
        e.kind = "news"
        e.version = "v2"
        ctx.claim.citations[0].document = "wrong"
        h = run(ctx)
        for k in ("T1.3", "T3.1", "T5.2"):
            self.assertEqual(row(h, k).verdict, "FAIL")
        self.assertEqual(row(h, "T1.2").verdict, "UNRESOLVED")
        ctx.claim.citations = []
        self.assertEqual(row(run(ctx), "T1.1").verdict, "FAIL")

    def test_mixed(self):
        ctx = build("cutoff")
        ctx.evidence["E2"] = ctx.evidence["E1"].model_copy(
            update={"version": "v2", "supersedes": "v1"}
        )
        ctx.claim.citations.append(
            ctx.claim.citations[0].model_copy(update={"evidence": "E2"})
        )
        self.assertEqual(row(run(ctx), "T3.2").verdict, "FAIL")

    def test_offset(self):
        ctx = build("sign")
        ctx.claim.citations[0].offset = 4
        h = run(ctx, "T1")
        self.assertEqual(row(h, "T1.4", 1).verdict, "PASS")
        ctx.evidence["E1"].text += " Synthetic"
        self.assertEqual(run(ctx, "T1").repair_rounds, 0)

    def test_version(self):
        ctx = build("premium")
        ctx.claim.bindings["a"].used_version = None
        self.assertEqual(row(run(ctx), "T4.1").verdict, "UNRESOLVED")
        ctx.claim.bindings["a"].used_version = "wrong"
        self.assertEqual(row(run(ctx), "T4.1").verdict, "FAIL")

    def test_no_source(self):
        ctx = build("sign")
        ctx.evidence.clear()
        self.assertEqual(run(ctx).final["structured"].decision, "UNRESOLVED")

    def test_not_independent(self):
        ctx = build("sign")
        ctx.evidence["E1"].independent = False
        self.assertEqual(run(ctx).repair_rounds, 0)

    def test_alias_and_role(self):
        ctx = build("unit-good")
        f = ctx.claim.facts["a"]
        f.entity = "A"
        self.assertEqual(row(run(ctx), "F3").verdict, "FAIL")
        ctx.aliases = {"A": "Issuer A"}
        self.assertEqual(row(run(ctx), "F3").verdict, "PASS")
        f.role = "buyer"
        ctx.evidence["E1"].facts["a"].role = "target"
        self.assertEqual(row(run(ctx), "F3").verdict, "FAIL")

    def test_dimensions(self):
        ctx = build("sign")
        f = ctx.claim.facts["a"]
        f.unit = "ratio"
        f.value = "0.005"
        f.direction = "increase"
        self.assertEqual(row(run(ctx), "F2").verdict, "PASS")
        f.unit = "pp"
        self.assertEqual(row(run(ctx), "F6").verdict, "FAIL")
        f.unit = "bps"
        f.value = "50"
        ctx.evidence["E1"].facts["a"].unit = "pp"
        self.assertEqual(row(run(ctx), "F2").verdict, "PASS")

    def test_scope(self):
        ctx = build("sign")
        ctx.claim.facts["a"].scope = "segment"
        self.assertEqual(row(run(ctx), "F2").verdict, "UNRESOLVED")

    def test_instant(self):
        ctx = build("unit-good")
        f = ctx.claim.facts["a"]
        f.period = "instant"
        f.start = None
        self.assertEqual(row(run(ctx), "F5").verdict, "FAIL")

    def test_number(self):
        self.assertEqual(number("(1,000.25)"), number("-1000.25"))
        for s in ("1,00", "missing", "(-1)", "NaN", "", None):
            self.assertIsNone(number(s))

    def test_precision(self):
        ctx = build("unit-good")
        f = ctx.claim.facts["a"]
        s = ctx.evidence["E1"].facts["a"]
        s.value = "10040"
        f.value = "10"
        f.approximate = True
        self.assertEqual(row(run(ctx), "F2").verdict, "UNRESOLVED")
        ctx.precision["revenue"] = Precision(mode="half_up", allow_approx=True)
        self.assertEqual(row(run(ctx), "F2").verdict, "PASS")
        s.disclosed_places = 0
        ctx.precision["revenue"].places = 5
        self.assertEqual(row(run(ctx), "F2").code, "INSUFFICIENT_DISCLOSURE_PRECISION")
        self.assertEqual(
            compare(
                "F2",
                "t",
                f,
                number("10.5"),
                Precision(mode="half_even", allow_approx=True),
            ).verdict,
            "PASS",
        )

    def test_denominator(self):
        ctx = build("premium")
        for f in [ctx.claim.facts["b"], ctx.evidence["E1"].facts["b"]]:
            f.value = "0"
        self.assertEqual(row(run(ctx), "C7").verdict, "UNRESOLVED")
        del ctx.claim.calculation.inputs["unaffected_price"]
        self.assertEqual(row(run(ctx), "C7").verdict, "UNRESOLVED")

    def test_wrong_formula(self):
        ctx = build("premium")
        ctx.claim.calculation.observed = "(offer_price-unaffected_price)/offer_price"
        self.assertEqual(row(run(ctx), "C4").verdict, "FAIL")

    def test_fx(self):
        ctx = build("premium")
        ctx.claim.facts["a"].currency = "EUR"
        h = run(ctx)
        self.assertEqual(row(h, "F6").verdict, "UNRESOLVED")
        self.assertEqual(row(h, "C6").verdict, "UNRESOLVED")

    def test_other_formulas(self):
        for formula, a, b, w in [
            ("growth", "current_revenue", "prior_revenue", "20"),
            ("net_margin", "net_income", "revenue", "120"),
            ("ev_ebitda", "enterprise_value", "ebitda", "1.2"),
            ("to_ev", "equity_value", "net_debt", "220"),
            ("to_equity", "enterprise_value", "net_debt", "20"),
        ]:
            with self.subTest(formula=formula):
                ctx = build("premium")
                c = ctx.claim.calculation
                c.formula = formula
                c.inputs = {a: "a", b: "b"}
                bridge = formula.startswith("to_")
                if bridge:
                    c.adjustments = {b: 1 if formula == "to_ev" else -1}
                    c.adjustments_complete = True
                c.observed = expression(c)
                c.result = FinancialFact(
                    value=w,
                    unit="money"
                    if bridge
                    else "multiple"
                    if formula == "ev_ebitda"
                    else "percent",
                    currency="USD" if bridge else None,
                )
                for key, role in [("a", a), ("b", b)]:
                    f = ctx.claim.facts[key]
                    f.concept = "revenue" if formula == "growth" else role
                    f.unit = "money"
                    year = (
                        2023
                        if formula == "growth" and key == "b"
                        else 2022
                        if formula == "growth"
                        else 2025
                    )
                    if formula == "growth":
                        year = 2022 if key == "b" else 2023
                    f.end = date(year, 12, 31)
                    if not bridge and role != "enterprise_value":
                        f.period = "FY"
                        f.start = date(year, 1, 1)
                    ctx.evidence["E1"].facts[key] = f.model_copy()
                h = run(ctx)
                self.assertEqual(row(h, "C7").verdict, "PASS")
                if bridge:
                    c.adjustments_complete = False
                    self.assertEqual(row(run(ctx), "C7").verdict, "UNRESOLVED")

    def test_deferred(self):
        h = run(build("sign"), "F1", "F4", "F7", "C1", "C3", "C5", "T2", "T6")
        self.assertTrue(
            all(r.status in ("NOT_EVALUATED", "N/A") for r in h.attempts[0].results)
        )
        self.assertEqual(h.final["test"].decision, "SUSPENDED")

    def test_na(self):
        self.assertEqual(run(build("sign"), "C4").final["test"].decision, "SUSPENDED")
        self.assertEqual(run(build("sign")).attempts[0].results[-1].rule, "F2")

    def test_error(self):
        def broken(*args):
            raise RuntimeError("synthetic error")

        h = certify(build("sign"), verifier=broken)
        self.assertEqual(h.final["structured"].decision, "SUSPENDED")
        self.assertIsNone(row(h, "F2").verdict)

    def test_limit(self):
        def bad(ctx, rows):
            r = repair(ctx, rows)
            r.candidate.facts["a"].value = str(-100 - ctx.claim.version)
            return r

        h = certify(build("sign"), planner=bad)
        self.assertEqual((h.repair_rounds, h.stop_reason), (2, "REPAIR_LIMIT"))
        self.assertEqual(h.final["structured"].decision, "REJECTED")

    def test_regression(self):
        def bad(ctx, rows):
            r = repair(ctx, rows)
            r.candidate.facts["a"].entity = "wrong"
            return r

        h = certify(build("sign"), planner=bad)
        self.assertEqual(h.stop_reason, "REGRESSION_REVIEW")
        self.assertEqual(h.final["structured"].decision, "REJECTED")

    def test_labels(self):
        ctx = build("sign")
        with self.assertRaises(ValidationError):
            VerificationContext(**ctx.model_dump(), ground_truth="PASS")
        with self.assertRaises(ValueError):
            expand(["F99"])

    def test_zero_generation(self):
        with (
            patch(
                "pce.engine.DummyBackend._generate_from_context",
                side_effect=AssertionError,
            ) as a,
            patch(
                "pce.engine.DummyBackend._generate_from_raw", side_effect=AssertionError
            ) as b,
        ):
            run(build("premium"))
            a.assert_not_called()
            b.assert_not_called()

    def test_context(self):
        import json

        import httpx2
        from mellea import MelleaSession
        from mellea.backends.openai import OpenAIBackend
        from mellea.core import CBlock, ModelOutputThunk, Requirement
        from mellea.stdlib.context.chat import ChatContext
        from mellea.stdlib.context.simple import SimpleContext

        calls = []

        async def respond(client, request, **kwargs):
            calls.append(str(json.loads(request.content)["messages"]))
            return httpx2.Response(
                200,
                request=request,
                json={
                    "id": "offline",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "offline",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "yes"},
                        }
                    ],
                },
            )

        backend = OpenAIBackend(
            "gpt-5-mini",
            api_key="offline",
            base_url="http://127.0.0.1:1/v1",
            max_retries=0,
        )
        with patch.object(httpx2.AsyncClient, "send", respond):
            for cls, tag in [
                (SimpleContext, "EV0"),
                (ChatContext, "EV1"),
                (ChatContext, "EV2"),
            ]:
                MelleaSession(backend, ctx=cls()).validate(
                    Requirement("Supported?"),
                    input=CBlock(tag),
                    output=ModelOutputThunk("CLAIM99"),
                )
                self.assertEqual(tag in calls[-1], cls is ChatContext)
                self.assertIn("CLAIM99", calls[-1])
            self.assertNotIn("EV1", calls[-1])
            self.assertEqual(len(calls), 3)

    def test_two_step(self):
        ctx = build("premium")
        ctx.claim.facts["a"].value = "119"
        h = run(ctx)
        self.assertEqual(h.repair_rounds, 2)
        self.assertEqual(h.final["numerical"].decision, "CERTIFIED")
        self.assertEqual(row(h, "C7", 0).status, "BLOCKED")
        self.assertEqual(row(h, "C7", 1).verdict, "FAIL")
        self.assertEqual(row(h, "C7", 2).verdict, "PASS")

    def test_optional_scope(self):
        ctx = build("unit-good")
        ctx.profiles[0].optional = ["F1"]
        self.assertEqual(run(ctx).final["structured"].decision, "CERTIFIED")
        self.assertEqual(run(ctx, "F1", "F2").final["test"].decision, "SUSPENDED")

    def test_direction_only(self):
        ctx = build("sign")
        ctx.claim.facts["a"].value = "+0.5"
        self.assertEqual(row(run(ctx), "F2").code, "DIRECTION_MISMATCH")

    def test_no_level2_inference(self):
        ctx = build("sign")
        ctx.level = 2
        ctx.claim.facts.clear()
        self.assertEqual(run(ctx).final["structured"].decision, "UNRESOLVED")

    def test_rounding_exact(self):
        ctx = build("premium")
        for f in [ctx.claim.facts["b"], ctx.evidence["E1"].facts["b"]]:
            f.value = "90"
        self.assertEqual(run(ctx).repair_rounds, 0)
        ctx.precision["premium"] = Precision(mode="half_up", places=2)
        self.assertEqual(
            run(ctx).repairs[0].candidate.calculation.result.value, "33.33"
        )

    def test_no_calculation_scope(self):
        h = run(build("unit-good"), "C7")
        self.assertEqual(h.final["test"].decision, "SUSPENDED")
        self.assertEqual(row(h, "C7").status, "N/A")

    def test_specified_version(self):
        ctx = build("premium")
        ctx.versions["D"] = "v2"
        h = run(ctx)
        self.assertEqual(h.final["numerical"].decision, "REJECTED")
        self.assertEqual(row(h, "T4.1").verdict, "FAIL")
        self.assertEqual(h.repair_rounds, 0)
