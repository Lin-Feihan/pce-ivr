"""Report-level controls. All generation and authority inputs are scripted."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pce.evidence import read_filings, resolve
from pce.extraction import ScriptedBackend
from pce.pipeline import run_report_review
from pce.records import Gate
from pce.release_policy import Authority
from pce.routing import Policy

ROOT = Path("examples/pipeline")


def read(name):
    return json.loads((ROOT / name).read_bytes())


def sample():
    return read("mock.json")[0]["items"], read("policy.json"), read("sources.json")


def process(items, policy, sources, *answers, text=None, authority=None, **kwargs):
    if text is None:
        text = "\n".join(x["text"] for x in items)
    final, a, g = run_report_review(
        text,
        Policy.model_validate(policy),
        sources,
        ScriptedBackend([{"items": items}, {"gaps": []}, *answers]),
        authority=authority,
        **kwargs,
    )
    assert g["delivery_permitted"] is False
    if any(i.startswith("PIPELINE_ERROR") for i in a["issues"]):
        raise AssertionError(a["issues"])
    return final, a, g


def simple(value="100"):
    items, p, s = sample()
    p["tasks"] = {"a": p["tasks"]["a"]}
    items[0]["fact"]["value"] = value
    items[0]["text"] = "Offer price USD " + value + " per share."
    return items[:1], p, s


def transaction():
    folder = Path("examples/semantic")
    raw = json.loads((folder / "claim.json").read_bytes())
    x = raw["claim"]
    return (
        [
            {
                "id": "sale",
                "block": 0,
                "offset": 0,
                "text": x["text"],
                "references": x["citations"],
                "kind": "transaction",
            }
        ],
        {"tasks": {"sale": {"review": {"anchors": ["A", "B"]}}}},
        {"E1": {"fixture": raw["evidence"]["E1"]}},
        json.loads((folder / "mock.json").read_bytes()),
    )


def approve(g, **changes):
    rows = []
    for key in g["disclosures"]:
        data = {
            "claim": g["snapshot"],
            "version": g["report_version"],
            "item": key,
            "actor": "fa",
            "scope": "accept_uncertainty",
            "reason": "Disclosed estimate",
            "time": "2026-02-02T00:00:00Z",
            "decision": "approved",
        }
        rows.append(dict(data, **changes))
    return Authority(
        created="2026-02-01T00:00:00Z",
        as_of="2026-02-03T00:00:00Z",
        advisors=["fa"],
        decisions=rows,
    )


def approve_publish(g):
    auth = approve(g)
    auth.gate = Gate(
        scope="publish",
        authorized=["chair"],
        created=auth.created,
        as_of=auth.as_of,
        complete=True,
        records=[
            {
                "claim": g["snapshot"],
                "version": g["report_version"],
                "actor": "chair",
                "time": auth.as_of,
                "scope": "publish",
                "decision": "approved",
            }
        ],
    )
    return auth


class EndToEnd(unittest.TestCase):
    def test_e1_valid_fact_needs_no_repair(self):
        _, a, g = process(*simple())
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertEqual(len(a["calls"]), 2)
        self.assertFalse(a["edits"])

    def test_e2_sign_error_is_corrected_before_release(self):
        text, a, g = process(*simple("-100"))
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertNotIn("-100", text)
        self.assertEqual(a["edits"][0]["trigger"]["code"], "DIRECTION_MISMATCH")

    def test_e3_revised_transaction_is_rechecked(self):
        x, p, s, answers = transaction()
        text, a, g = process(x, p, s, *answers)
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertEqual(text, s["E1"]["fixture"]["text"])
        self.assertEqual(
            [c["format"] for c in a["calls"]],
            ["Extraction", "CoverageReview", "Judgment", "Revision", "Judgment"],
        )
        self.assertEqual(a["calls"][-1]["payload"]["claim"]["version"], 1)
        self.assertEqual(a["calls"][2]["payload"]["documents"]["E1"], text)

    def test_e4_premium_is_recomputed_after_input_repair(self):
        text, a, g = process(*sample())
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertEqual([r["claim"] for r in a["edits"]], ["b", "premium"])
        self.assertIn("11.11%", text)
        rr = a["rounds"]
        self.assertEqual([len(i["checks"]) for i in rr], [3, 3, 3])
        statuses = []
        for i in rr:
            rows = i["checks"]["premium"]["history"]["attempts"][0]["results"]
            statuses.extend(
                r["verdict"] or r["status"] for r in rows if r["rule"] == "C7"
            )
        self.assertEqual(statuses, ["BLOCKED", "FAIL", "PASS"])

    @unittest.skipUnless(os.getenv("XBRL_DIR"), "Requires pinned filings")
    def test_e5_filing_mismatch_blocks_fact_check(self):
        path = Path("examples/xbrl")
        filings = read_filings(Path(os.environ["XBRL_DIR"]), path / "registry.json")
        case = json.loads((path / "claims.json").read_bytes())[4]
        c = case["claim"]
        x = {
            "id": "item",
            "kind": "fact",
            "text": c["text"],
            "block": 0,
            "offset": 0,
            "fact": c["facts"]["item"],
            "references": [{"evidence": "filing"}],
        }
        _, _a, g = process(
            [x],
            {"tasks": {"item": {"binding": c["bindings"]["item"]}}},
            {"filing": {"filing": case["document"]}},
            filings=filings,
        )
        self.assertEqual(g["decision"], "WITHHELD")
        self.assertTrue(any("F7" in s and "FAIL" in s for s in g["blockers"]))
        self.assertTrue(any("F2" in s and "BLOCKED" in s for s in g["blockers"]))

    def test_e6_unresolved_assumption_requires_disclosure_acceptance(self):
        x, p, s, answers = transaction()
        x[0]["kind"] = "assumption"
        p["tasks"]["sale"]["review"]["scenario"] = {
            "required": {
                "g": {"kind": "forecast", "unit": "percent", "allowed_sources": ["E1"]}
            },
            "observed": {},
        }
        x[0]["text"] = "Approval is assumed."
        s["E1"]["fixture"]["text"] = x[0]["text"]
        answers[2]["citations"][0]["quote"] = x[0]["text"]

        def go(auth):
            return process(x, p, s, answers[2], authority=auth)

        _, _, g = go(None)
        self.assertEqual(g["decision"], "PENDING_REVIEW")
        text, a, g2 = go(approve(g))
        self.assertIn("Unresolved checks", text)
        self.assertEqual(g2["decision"], "AUTHORIZED_WITH_DISCLOSURE")
        self.assertTrue(
            any(
                r["verdict"] == "UNRESOLVED"
                for r in a["rounds"][0]["checks"]["sale"]["history"]["attempts"][0][
                    "results"
                ]
            )
        )
        for change in [
            {"actor": "bad"},
            {"decision": "revoked"},
            {"reason": ""},
            {"version": 12},
            {"expires": "2026-02-03T00:00:00Z"},
        ]:
            self.assertEqual(go(approve(g, **change))[2]["decision"], "PENDING_REVIEW")

    def test_e7_publish_approval_must_match_report_version(self):
        x, p, s = simple()
        p["approval_required"] = True
        _, _, g = process(x, p, s)
        self.assertEqual(g["decision"], "PENDING_REVIEW")
        auth = approve_publish(g)
        self.assertEqual(process(x, p, s, authority=auth)[2]["decision"], "AUTHORIZED")
        auth.gate.records[0].version = 1
        self.assertEqual(process(x, p, s, authority=auth)[2]["decision"], "WITHHELD")

    def test_revised_report_requires_fresh_publish_approval(self):
        items, policy, sources = simple()
        policy.update(approval_required=True, version=1)
        _, _, v1 = process(items, policy, sources)
        self.assertEqual(v1["report_version"], 1)
        self.assertEqual(v1["pending"], ["T6"])
        approval = approve_publish(v1)
        original, _, approved = process(items, policy, sources, authority=approval)
        self.assertEqual(approved["decision"], "AUTHORIZED")

        items[0]["text"] = "The offer price is USD 100 per share."
        policy["version"] = 2
        revised, _, v2 = process(items, policy, sources, authority=approval)
        self.assertNotEqual(revised, original)
        self.assertEqual(v2["report_version"], 2)
        self.assertNotEqual(v2["snapshot"], v1["snapshot"])
        self.assertEqual(v2["decision"], "WITHHELD")
        self.assertEqual(v2["blockers"], ["APPROVAL_MISSING"])

        _, _, renewed = process(items, policy, sources, authority=approve_publish(v2))
        self.assertEqual(renewed["decision"], "AUTHORIZED")

    def test_e8_regression_after_repair_blocks_release(self):
        x, p, s, answers = transaction()
        another = dict(x[0], id="other", block=1, text="Other conclusion.")
        _, a, g = process(
            [*x, another],
            p,
            s,
            answers[0],
            answers[2],
            answers[1],
            answers[2],
            answers[0],
        )
        self.assertIn("REGRESSION_REVIEW", a["issues"])
        self.assertEqual(g["decision"], "WITHHELD")


class Boundaries(unittest.TestCase):
    def test_structure(self):
        x, p, s = simple()
        for items in [
            [],
            x + x,
            [dict(x[0], offset=3)],
            [dict(x[0], depends=["a"])],
            [dict(x[0], depends=["absent"])],
        ]:
            self.assertEqual(process(items, p, s)[2]["decision"], "WITHHELD")
        self.assertEqual(
            process(x, p, s, text=x[0]["text"] + "\n[^1]: missed")[2]["decision"],
            "WITHHELD",
        )

    def test_blocked_even_after_acceptance(self):
        x, p, s = simple()
        s["E1"]["fixture"]["facts"]["a"]["concept"] = None
        _, _, g = process(x, p, s)
        self.assertTrue(g["disclosures"])
        self.assertEqual(
            process(x, p, s, authority=approve(g))[2]["decision"], "WITHHELD"
        )

    def test_conflict(self):
        x, p, s = simple("50")
        p["required"] = ["F1"]
        answer = {
            "relation": "support",
            "rationale": "mock",
            "citations": [{"evidence": "E1", "offset": 0, "quote": "Offer"}],
        }
        _, a, g = process(x, p, s, answer)
        self.assertIn("F1/F2", a["issues"][0])
        self.assertEqual(g["decision"], "WITHHELD")

    def test_no_overwrite(self):
        x, p, s = simple()
        p["required"] = ["F1"]
        s["E1"]["fixture"]["facts"] = {}
        _, _, g = process(
            x,
            p,
            s,
            {
                "relation": "support",
                "rationale": "mock",
                "citations": [{"evidence": "E1", "offset": 0, "quote": "Offer"}],
            },
        )
        self.assertEqual(g["decision"], "WITHHELD")

    def test_method(self):
        x, p, s, answers = transaction()
        x[0]["kind"] = "recommendation"
        p["tasks"]["sale"]["review"]["method"] = {
            "analysis": "price_comparison",
            "allowed": ["price_comparison"],
            "objective": "evaluate price",
            "compare": ["tax"],
            "left": {"tax": "pre"},
            "right": {"tax": "post"},
        }
        _, _, g = process(x, p, s, answers[2])
        self.assertTrue(any("C1" in v and "FAIL" in v for v in g["blockers"]))

    def test_bad_schema(self):
        self.assertEqual(
            run_report_review("x", Policy(), {}, ScriptedBackend([{}]))[2]["decision"],
            "WITHHELD",
        )

    def test_files(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.htm").write_text("<p>Evidence</p><script>ignore</script>")
            docs, m = resolve(
                ["A", "B", "C"],
                {"A": {"path": "a.htm"}, "B": {"url": "https://example.org/x.txt"}},
                root,
                lambda url: (403, b""),
            )
            self.assertEqual(docs["A"].text, "Evidence")
            self.assertEqual(m["B"]["status"], "ACCESS_DENIED")
            self.assertEqual(m["C"]["status"], "NOT_FOUND")

    def test_table_and_limit(self):
        x, p, s = simple("80")
        x[0]["offset"] = 2
        text = "| " + x[0]["text"] + " |"
        self.assertIn("100", process(x, p, s, text=text)[0])
        p["rounds"] = 0
        self.assertEqual(process(x, p, s, text=text)[1]["stop"], "REPAIR_LIMIT")

    def test_stale_evidence(self):
        x, p, s, answers = transaction()
        missing = dict(answers[2], relation="insufficient")
        g = process(x, p, s, missing)[2]
        s["E1"]["fixture"]["version"] = "v2"
        self.assertEqual(
            process(x, p, s, missing, authority=approve(g))[2]["decision"],
            "PENDING_REVIEW",
        )

    def test_skipped_number(self):
        x, p, s = simple()
        g = run_report_review(
            x[0]["text"] + "\nRevenue 10",
            Policy.model_validate(p),
            s,
            ScriptedBackend([{"items": x, "skipped": {"1": "header"}}]),
        )[2]
        self.assertIn("skipped_numeric:1", g["blockers"])

    def test_overlap(self):
        x, p, s = simple()
        p["tasks"]["other"] = p["tasks"]["a"]
        _, a, g = run_report_review(
            x[0]["text"],
            Policy.model_validate(p),
            s,
            ScriptedBackend([{"items": x + [dict(x[0], id="other")]}, {"gaps": []}]),
        )
        self.assertEqual(g["decision"], "WITHHELD")
        self.assertIn("Overlapping", str(a["issues"]))

    def test_unobserved_action(self):
        x, p, s, _ = transaction()
        x[0]["kind"] = "action"
        self.assertEqual(process(x, p, s)[2]["decision"], "WITHHELD")

    def test_constrained_rewrite(self):
        x, p, s, answers = transaction()
        p["tasks"]["sale"]["rewrite"] = True
        revision = {
            "basis": answers[1]["passage"],
            "text": "Subject to approval, A may buy B.",
        }
        text, _, g = process(x, p, s, answers[0], revision, answers[2])
        self.assertEqual(g["decision"], "AUTHORIZED")
        self.assertEqual(text, revision["text"])
        revision["text"] += " For $55."
        self.assertEqual(
            process(x, p, s, answers[0], revision)[2]["decision"], "WITHHELD"
        )

    def test_hybrid_unknown_basis(self):
        x, p, s, answers = transaction()
        x[0]["kind"] = "judgment"
        p["tasks"]["sale"]["review"].update(
            semantic=["C1"],
            method={
                "analysis": "compare",
                "allowed": ["compare"],
                "objective": "comparison",
                "compare": ["tax"],
                "left": {},
                "right": {},
            },
        )
        _, a, g = process(x, p, s, answers[2], answers[2])
        self.assertEqual(g["decision"], "PENDING_REVIEW")
        self.assertEqual(
            [
                v["verdict"]
                for v in a["rounds"][0]["checks"]["sale"]["methods"]
                if v["rule"] == "C1"
            ],
            ["UNRESOLVED", "PASS"],
        )

    def test_no_judge(self):
        x, p, s, _ = transaction()
        _, a, g = process(x, p, s)
        self.assertEqual(g["decision"], "PENDING_REVIEW")
        self.assertEqual(len(a["calls"]), 2)

    def test_extracted_assumption(self):
        x, p, s, answers = transaction()
        x[0]["kind"] = "forecast"
        x[0]["text"] = "Growth forecast 12%."
        x[0]["assumptions"] = {
            "g": {"value": 12, "unit": "percent", "kind": "forecast", "disclosed": True}
        }
        p["tasks"]["sale"]["review"]["scenario"] = {
            "required": {
                "g": {
                    "kind": "forecast",
                    "unit": "percent",
                    "maximum": 10,
                    "allowed_sources": ["E1"],
                }
            },
            "observed": {},
        }
        _, _, g = process(x, p, s, answers[2])
        self.assertTrue(any("C3" in k and "FAIL" in k for k in g["blockers"]))


class ArchiveChecks(unittest.TestCase):
    def test_remaining_numbers(self):
        for extra in [
            " Another offer is USD 900.",
            " Margin 8%.",
            " Total 42.",
            " Plus 100.",
        ]:
            x, p, s = simple()
            for include in (True, False):
                y = dict(x[0])
                if include:
                    y["text"] += extra
                _, _, g = process([y], p, s, text=x[0]["text"] + extra)
                self.assertEqual(g["decision"], "WITHHELD")
                self.assertIn("unmapped_number:0", g["blockers"])

    def test_inconsistent_units(self):
        for text in [
            "EUR 100 per share",
            "USD 100 million per share",
            "USD 100%",
            "100 basis points",
        ]:
            x, p, s = simple()
            x[0]["text"] = text
            self.assertEqual(process(x, p, s)[2]["decision"], "WITHHELD")

    def test_clipped_currency(self):
        x, p, s = simple()
        x[0].update(text="100 per share.", offset=4)
        self.assertIn(
            "currency:a", process(x, p, s, text="EUR 100 per share.")[2]["blockers"]
        )

    def test_unavailable_additional_citation(self):
        for source in [{}, {"url": "https://example.org/d.txt"}]:
            x, p, s = simple()
            x[0]["references"] = [{"evidence": "E1"}, {"evidence": "E2"}]
            s["E2"] = source
            _, a, g = process(x, p, s, fetch=lambda url: (403, b""))
            self.assertEqual(g["decision"], "PENDING_REVIEW")
            self.assertIn("E2", g["disclosures"].values())
            self.assertIn(a["manifest"]["E2"]["status"], ["NOT_FOUND", "ACCESS_DENIED"])

    def test_case_grounding(self):
        items, p, s = sample()
        self.assertEqual(
            (ROOT / "report.md").read_text().splitlines(), [x["text"] for x in items]
        )
        for x in items[:2]:
            f = x["fact"]
            for token in [
                f["entity"],
                f["scope"],
                f["end"],
                f["currency"],
                f["value"],
                "[E1]",
                "document D",
            ]:
                self.assertIn(token, x["text"])
            self.assertEqual(
                p["tasks"][x["id"]]["binding"]["used_version"],
                s["E1"]["fixture"]["version"],
            )
