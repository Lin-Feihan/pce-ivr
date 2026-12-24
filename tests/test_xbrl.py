"""Synthetic claims over pinned public filings. No expected verdicts in requests."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from defusedxml.ElementTree import parse

from pce.engine import REGISTRY, certify
from pce.models import Calculation, CertificationProfile, FinancialFact
from pce.xbrl import Input, checked, configuration, load, run, scope_for


def find(h, k, i=0, key="item"):
    return next(r for r in h.attempts[i].results if r.rule == k and r.target == key)


def set_case(c, tag, scope, value, fid, direct=True):
    f = c.claim.facts["item"]
    f.concept, f.scope, f.value = tag, scope, value
    b = c.claim.bindings["item"]
    b.field, b.attribution_confirmed = fid, direct
    c.claim.text = f"FY2024 {scope} {tag}: USD {value} million"
    return c


@unittest.skipUnless(os.getenv("XBRL_DIR"), "Requires local Inline XBRL and FASB files")
class Generalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path("examples/xbrl")
        cfg = configuration(folder / "registry.json")
        cls.config = cfg
        cls.sources = {
            f["document"]: f for f in load(Path(os.environ["XBRL_DIR"]), cfg)
        }
        cls.cases = {name: [] for name in cls.sources}
        for row in json.loads((folder / "claims.json").read_bytes()):
            cls.cases[row.pop("document")].append(Input.model_validate(row))

        cls.source = cls.sources["aapl-20240928.htm"]

    def test_matrix(self):
        self.assertEqual(len(self.sources), 3)
        for name, cases in self.cases.items():
            self.assertEqual(len(cases), 7)
            for i, case in enumerate(cases):
                with self.subTest(name=name, i=i):
                    h = run(case, self.sources[name])
                    rows = {r.rule: r for r in h.attempts[0].results}
                    self.assertEqual(
                        rows["F4"].verdict, {1: "FAIL", 2: "UNRESOLVED"}.get(i, "PASS")
                    )
                    self.assertEqual(
                        rows["F7"].verdict, {4: "FAIL", 5: "UNRESOLVED"}.get(i, "PASS")
                    )
                    if i in (1, 2, 4, 5):
                        self.assertEqual(rows["F2"].status, "BLOCKED")
                        self.assertEqual(
                            rows["F2"].root, ["F4:item" if i < 4 else "F7:item"]
                        )
                    else:
                        self.assertEqual(rows["F2"].verdict, "PASS")
                    self.assertEqual(
                        h.final["comparable"].decision,
                        [
                            "CERTIFIED",
                            "REJECTED",
                            "UNRESOLVED",
                            "CERTIFIED",
                            "REJECTED",
                            "UNRESOLVED",
                            "CERTIFIED",
                        ][i],
                    )
                    self.assertEqual(h.repair_rounds, 0)
        self.assertFalse(REGISTRY["F4"].active)

    def test_versioned_qnames(self):
        for name, s in self.sources.items():
            c = self.cases[name][0].model_copy(deep=True)
            tag = s["records"]["net_income/consolidated"]["tag"]
            self.assertTrue(s["taxonomy"][tag]["documentation"])
            for concept, decision in [
                (tag, "CERTIFIED"),
                ("{urn:custom}NetIncomeLoss", "UNRESOLVED"),
            ]:
                c.claim.facts["item"].concept = concept
                self.assertEqual(run(c, s).final["comparable"].decision, decision)

    def test_no_partial_match(self):
        for s in self.sources.values():
            dims = next(
                v["dimensions"] for v in s["records"].values() if v["dimensions"]
            )
            self.assertIsNone(scope_for(s["policy"], dict(dims, Region="Other")))

    def test_indirect_scope(self):
        for name, s in self.sources.items():
            c = self.cases[name][4].model_copy(deep=True)
            c.claim.bindings["item"].attribution_confirmed = False
            self.assertEqual(run(c, s).final["comparable"].decision, "UNRESOLVED")

    def test_numeric_repair(self):
        for name, s in self.sources.items():
            c = self.cases[name][0].model_copy(deep=True)
            c.claim.facts["item"].value = "1"
            h = run(c, s)
            self.assertEqual(h.repair_rounds, 1)
            self.assertEqual(h.final["comparable"].decision, "CERTIFIED")

    def test_calculation_dependency(self):
        for name, s in self.sources.items():
            c = self.cases[name][0].model_copy(deep=True)
            sales = self.cases[name][4].claim
            c.claim.facts["sales"] = sales.facts["item"]
            c.claim.bindings["sales"] = sales.bindings["item"]
            c.claim.calculation = Calculation(
                formula="net_margin",
                inputs={"net_income": "item", "revenue": "sales"},
                result=FinancialFact(value="20", unit="percent"),
                definition_source="test",
            )
            c.profiles = [CertificationProfile(name="inputs", required=["C2", "C6"])]
            h = run(c, s)
            self.assertEqual(h.final["inputs"].issues, ["F7:sales"])
            for rule in ["C2", "C6"]:
                self.assertTrue(
                    any(
                        r.rule == rule
                        and r.root == ["F7:sales"]
                        and r.status == "BLOCKED"
                        for r in h.attempts[0].results
                    )
                )

    def case(self, n=1):
        return self.cases[self.source["document"]][n - 1].model_copy(deep=True)

    def verify(self, c):
        h = run(c, self.source)
        self.assertFalse(
            any(r.status == "SYSTEM_ERROR" for a in h.attempts for r in a.results)
        )
        return h

    def test_six_controls(self):
        for i, (rule, want) in enumerate(
            [
                ("F4", "PASS"),
                ("F4", "FAIL"),
                ("F4", "UNRESOLVED"),
                ("F7", "PASS"),
                ("F7", "FAIL"),
                ("F7", "UNRESOLVED"),
            ],
            1,
        ):
            with self.subTest(case=i):
                h = self.verify(self.case(i))
                r = find(h, rule)
                self.assertEqual(r.verdict, want)
                self.assertEqual(r.native_bool, want == "PASS")
                self.assertEqual(h.repair_rounds, 0)
                self.assertEqual(
                    find(h, "F2").status, "COMPLETED" if want == "PASS" else "BLOCKED"
                )
                if want != "PASS":
                    self.assertEqual(find(h, "F2").root, [rule + ":item"])
                self.assertEqual(len(h.final["comparable"].issues), int(want == "FAIL"))

    def test_actual_facts(self):
        records = self.source["records"]
        for key, amount, count in [
            ("net_income/consolidated", "93736", 4),
            ("revenue/consolidated", "391035", 3),
            ("revenue/iPhone", "201183", 1),
        ]:
            r = records[key]
            self.assertEqual(
                (r["data"]["value"], len([x["id"] for x in r["occurrences"]])),
                (amount, count),
            )
            self.assertNotIn("f-232", [x["id"] for x in r["occurrences"]])

    def test_alias(self):
        c = set_case(
            self.case(),
            "Total net sales",
            "consolidated",
            "391035",
            "revenue/consolidated",
        )
        self.assertEqual(find(self.verify(c), "F2").verdict, "PASS")
        c.claim.facts["item"].concept = "Net revenue"
        self.assertEqual(find(self.verify(c), "F4").verdict, "UNRESOLVED")

    def test_same_mismatch_no_attribution(self):
        for n, k in [(5, "F7"), (2, "F4")]:
            c = self.case(n)
            c.claim.bindings["item"].attribution_confirmed = False
            self.assertEqual(find(self.verify(c), k).verdict, "UNRESOLVED")

    def test_reverse_scope(self):
        c = set_case(
            self.case(), "Net Sales", "iPhone", "391035", "revenue/consolidated"
        )
        self.assertIn("Superset", find(self.verify(c), "F7").feedback)

    def test_unknown_context_not_group(self):
        c = self.case()
        c.claim.bindings["item"].field = "f-232"
        self.assertEqual(self.verify(c).final["comparable"].decision, "UNRESOLVED")

    def test_value_repair(self):
        c = set_case(
            self.case(),
            "Net Income",
            "consolidated",
            "93735",
            "net_income/consolidated",
        )
        h = self.verify(c)
        self.assertEqual(find(h, "F2").verdict, "FAIL")
        self.assertEqual(h.repair_rounds, 1)
        self.assertEqual(find(h, "F2", 1).verdict, "PASS")
        self.assertEqual(h.repairs[0].candidate.facts["item"].value, "93736")
        self.assertEqual(h.repairs[0].independent_evaluation, "PENDING")

    def test_entity_and_period(self):
        for attr, val in [("entity", "another"), ("period", "Q")]:
            c = self.case()
            setattr(c.claim.facts["item"], attr, val)
            self.assertEqual(find(self.verify(c), "F4").verdict, "UNRESOLVED")

    def test_missing_definition_and_no_scale_repair(self):
        c = self.case(3)
        c.claim.facts["item"].scale = "billion"
        self.assertEqual(self.verify(c).repair_rounds, 0)

    def test_margin(self):
        c = self.case()
        t = set_case(
            self.case(), "Net Sales", "consolidated", "391035", "revenue/consolidated"
        )
        c.claim.facts["sales"] = t.claim.facts["item"]
        c.claim.bindings["sales"] = t.claim.bindings["item"]
        c.claim.calculation = Calculation(
            formula="net_margin",
            inputs={"net_income": "item", "revenue": "sales"},
            result=FinancialFact(value="24", unit="percent"),
            definition_source="test policy",
        )
        c.profiles = [CertificationProfile(name="inputs", required=["C2", "C6"])]
        self.assertEqual(self.verify(c).final["inputs"].decision, "CERTIFIED")
        c.claim.bindings["sales"].field = "revenue/iPhone"
        h = self.verify(c)
        for k, t in [("C2", "revenue"), ("C6", c.claim.id)]:
            self.assertEqual(find(h, k, key=t).root, ["F7:sales"])
        self.assertEqual(h.final["inputs"].issues, ["F7:sales"])
        c.claim.bindings["sales"].field = "net_income/consolidated"
        h = self.verify(c)
        self.assertEqual(find(h, "C6", key=c.claim.id).root, ["F4:sales"])

    def test_no_backend_generation(self):
        with patch(
            "pce.engine.DummyBackend._generate_from_context", side_effect=AssertionError
        ) as m:
            self.verify(self.case())
            m.assert_not_called()

    def test_baseline_isolation(self):
        c = self.case()
        c.profiles = [CertificationProfile(name="concept", required=["F4"])]
        history = self.verify(c)
        self.assertEqual(history.final["concept"].decision, "CERTIFIED")
        self.assertFalse(REGISTRY["F4"].active)
        self.assertEqual(
            certify(history.request).final["concept"].decision, "SUSPENDED"
        )

    def test_value_and_id_leakage(self):
        c = self.case(2)
        c.case_id = "PASS"
        c.claim.facts["item"].value = "391035"
        self.assertEqual(find(self.verify(c), "F4").verdict, "FAIL")

    def test_source_integrity(self):
        with TemporaryDirectory() as d:
            name = self.source["document"]
            (Path(d) / name).write_bytes(b"<xbrl/>")
            with self.assertRaises(ValueError):
                checked(Path(d), name, self.config)

    @unittest.skipUnless(
        os.getenv("APPLE_FY24_DIR"), "Optional XML instance cross-check"
    )
    def test_instance_agreement(self):
        name = "aapl-20240928_htm.xml"
        xml = checked(
            Path(os.environ["APPLE_FY24_DIR"]),
            name,
            {
                "sha256": {
                    name: "1bf6615f47d53f87b10fd036b647fbb4e9ad59db51667761b42ee6666bb2241c"
                }
            },
        )
        nodes = {n.get("id"): n for n in parse(xml).getroot()}
        for rec in self.source["records"].values():
            for item in rec["occurrences"]:
                n = nodes[item["id"]]
                self.assertEqual(n.tag, rec["tag"])
                self.assertEqual(n.text, item["value"])
                for attr, key in [
                    ("unitRef", "unit_ref"),
                    ("contextRef", "context"),
                    ("decimals", "decimals"),
                ]:
                    self.assertEqual(n.get(attr), item[key])
