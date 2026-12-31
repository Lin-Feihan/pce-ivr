"""Frozen report profiles and evidence-specific rule dispatch."""

from dataclasses import dataclass
from typing import Literal

from pydantic import AwareDatetime, Field

from .calc import calculation, recompute
from .engine import certify, evaluate, expand
from .facts import factor, numeric, period, result, source_for
from .finance import assumptions, logic
from .models import (
    Binding,
    Calculation,
    CalculationPolicy,
    CertificationProfile,
    Claim,
    FinancialFact,
    Model,
    Precision,
    VerificationContext,
)
from .records import code_check, records
from .registry import REGISTRY
from .review import Review
from .semantic import judge
from .trace import sources
from .xbrl_checks import DEFAULTS, verify


class Task(CalculationPolicy):
    required: list[str] = Field(default_factory=list)
    binding: Binding | None = None
    rewrite: bool = False
    review: Review = Field(default_factory=Review)
    precision: dict[str, Precision] = Field(default_factory=dict)


class Policy(Model):
    mode: Literal["strict", "real-report"] = "strict"
    templates: dict[str, Task] = Field(default_factory=dict)
    aliases: dict[str, str] = Field(default_factory=dict)
    tasks: dict[str, Task] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)
    cutoff: AwareDatetime | None = None
    allowed_sources: list[str] | None = None
    versions: dict[str, str] = Field(default_factory=dict)
    check_http: bool = False
    reference_price_basis: Literal["last_trading_day_before_announcement"] | None = None
    approval_required: bool = False
    extraction_rounds: int = Field(default=2, ge=0, le=2)
    rounds: int = Field(default=2, ge=0, le=2)
    version: int = Field(default=0, ge=0)


RULES = {k: v.model_copy(deep=True) for k, v in DEFAULTS.items()}
for k in ("F1", "C1", "C3", "C5", "T2", "T6"):
    RULES[k].active = True
    RULES[k].method = "S" if k == "F1" else "H" if k in ("C1", "C3") else "D"
    RULES[k].version = "report-1"


def calculated(x):
    return bool(x.kind == "calculation" or x.formula or x.observed or x.inputs)


def dynamic_policy(policy, items):
    """Resolve operator-owned policies without treating extraction IDs as authority."""
    tasks = {}
    for x in items:
        keys = [f"kind:{x.kind}"]
        if x.fact and x.fact.concept:
            keys.insert(0, f"concept:{x.fact.concept}")
        if x.formula:
            keys.insert(0, f"formula:{x.formula}")
        template = next(
            (policy.templates[k] for k in keys if k in policy.templates), Task()
        )
        task = policy.tasks.get(x.id, template).model_copy(deep=True)
        if x.formula in REGISTRY and task.definition_source is None:
            task.definition_source = "PCE financial registry: " + x.formula
        tasks[x.id] = task
    return policy.model_copy(update={"tasks": tasks})


def bind_fact(x, policy, docs, filing_policies=None):
    """Never pick a source by numerical agreement or assert a version on its behalf."""
    t = policy.tasks[x.id]
    f = x.fact
    if t.binding or calculated(x) or not f:
        return None
    if not (f.entity and f.concept and f.scope and period(f)):
        return "INCOMPLETE_FACT_BASIS"
    aliases = policy.aliases
    matches = []
    for eid in sorted({r.evidence for r in x.references} & docs.keys()):
        labels = (filing_policies or {}).get(eid, {}).get("labels", {})
        for key, s in docs[eid].facts.items():
            if (
                aliases.get(f.entity, f.entity) == aliases.get(s.entity, s.entity)
                and (labels.get(f.concept, f.concept), f.scope, f.role) == (s.concept, s.scope, s.role)
                and period(f) == period(s)
            ):
                matches.append(Binding(evidence=eid, field=key))
    if len(matches) != 1:
        return "AMBIGUOUS_FACT_BINDING" if matches else "NO_MATCHING_FACT"
    t.binding = matches[0]
    return None


def select_required_checks(x, p, items=None, *, unresolved_citation=False):
    t = p.tasks.get(x.id, Task())
    r = set(p.required + t.required + t.review.semantic)
    local = p.mode == "real-report" and not (
        x.references or t.binding or x.conditions or unresolved_citation
        or x.support == "external"
    )
    disclosed = (
        local and x.kind == "assumption" and x.support == "report_assumption"
        and (not x.fact or x.fact.kind == "assumption") and not calculated(x)
    )
    premise_kinds = {
        "method": {"fact", "transaction", "calculation", "assumption", "forecast"},
        "judgment": {"fact", "transaction", "calculation", "assumption", "forecast", "method", "judgment"},
        "recommendation": {"method", "judgment"},
    }
    derived = (
        local and x.support == "derived" and not x.fact and x.depends and items
        and all(x.dependency_basis.get(i) in ("explicit", "inferred") for i in x.depends)
        and any(items[i].kind in premise_kinds.get(x.kind, ()) for i in x.depends)
    )
    process_only = local and x.kind == "action" and not x.fact and not calculated(x)
    if x.kind == "fact" or (x.fact and not calculated(x) and not disclosed) or t.binding:
        r.add("F2")
    if (
        x.support == "external" or x.conditions or (unresolved_citation and not x.references)
        or (x.kind not in ("fact", "calculation", "action") and not (derived or disclosed))
    ):
        r.add("F1")
    if (
        x.kind in ("method", "judgment", "recommendation")
        or t.review.method
        or x.analysis
    ):
        r.add("C1")
    if x.kind in ("forecast", "assumption") or t.review.scenario or x.assumptions:
        r.add("C3")
    if p.mode == "real-report":
        if (x.fact and x.fact.kind != "historical") or (
            items
            and any(
                items[i].kind in ("forecast", "assumption") or items[i].assumptions
                for i in [*x.inputs.values(), *x.depends]
            )
        ):
            r.add("C3")
        if calculated(x) and not x.inputs:
            r.add("T1.1")
    if x.kind == "action" or t.review.trace or x.reported_action:
        r.add("T2")
    if t.review.gate:
        r.add("T6")
    if t.review.code:
        r.add("C5")
    if calculated(x):
        r.update(["C1", "C7", "C4"])
        if items and any(
            not calculated(items[i])
            and items[i].fact
            and items[i].fact.kind != "historical"
            for i in x.inputs.values()
        ):
            r.add("C3")
    if (
        x.references or t.binding or unresolved_citation or x.support == "external"
        or (not calculated(x) and not (derived or disclosed or process_only))
        or (p.mode == "real-report" and "F1" in r)
    ):
        r.add("T1.1")
    if any(ref.document for ref in x.references):
        r.add("T1.3")
    if any(ref.quote or ref.offset is not None for ref in x.references):
        r.add("T1.4")
    if any(not ref.evidence.strip() for ref in x.references):
        raise ValueError("Empty reference")
    if p.check_http:
        r.add("T1.2")
    if p.versions:
        r.update(["T3.1", "T3.2"])
    if p.cutoff:
        r.add("T5.1")
    if p.allowed_sources is not None:
        r.add("T5.2")
    return expand(sorted(r), RULES)


@dataclass(frozen=True)
class Dependency:
    """Ephemeral proof from the current round, never accepted in request JSON."""

    claim: Claim
    certified: bool
    evidence_ids: list[str]
    exact: bool

    @classmethod
    def from_history(cls, history, version, parents):
        ctx = history.request
        claim = ctx.claim
        certified = (
            claim.version == version
            and history.final["report"].decision == "CERTIFIED"
            and all(p.certified for p in parents)
        )
        calc = claim.calculation
        exact = False
        if certified and calc and not calc.result.approximate:
            value = numeric(calc.result)
            exact = value is not None and value == recompute(calc, claim.facts)
        return cls(claim, certified, sources(ctx), exact)

    def verify(self, rule, key, fact):
        """Only a certified upstream output can replace a direct source field."""
        calc = self.claim.calculation
        if not self.certified:
            return result(
                rule,
                key,
                "UPSTREAM_UNCERTIFIED",
                status="BLOCKED",
                root=[f"claim:{key}@{self.claim.version}"],
            )
        if not calc:
            return None  # ordinary versioned source binding
        if calc.result != fact or self.claim.id != key:
            return result(rule, key, "STALE_DERIVATION", fail=True)
        if not self.exact:
            return result(rule, key, "EXACT_DERIVATION_REQUIRED")
        if not (
            fact.entity
            and fact.concept
            and fact.scope
            and period(fact)
            and factor(fact)
        ):
            return result(rule, key, "DERIVED_BASIS_REQUIRED")
        row = result(
            rule,
            key,
            feedback=f"Certified {calc.formula} from {key} v{self.claim.version}",
        )
        row.code = "VERIFIED_DERIVATION"
        return row


def materialize(x, items, version, p, docs, plan, upstream=None, *, extraction="scripted Mellea instruct"):
    task = p.tasks.get(x.id, Task())
    c = Claim(
        id=x.id,
        version=version,
        text=x.text,
        conditions=x.conditions,
        extraction=extraction,
        citations=x.references,
        downstream=[
            i.id for i in items.values() if x.id in [*i.depends, *i.inputs.values()]
        ],
    )
    if calculated(x):
        c.calculation = Calculation(
            formula=x.formula or "",
            observed=x.observed,
            inputs=x.inputs,
            result=x.fact or FinancialFact(),
            **task.model_dump(include=set(CalculationPolicy.model_fields)),
        )
        for dep in x.inputs.values():
            a = items[dep]
            c.facts[dep] = a.fact or FinancialFact()
            b = p.tasks.get(dep, Task()).binding
            if b and not calculated(a):
                c.bindings[dep] = b
            refs = upstream[dep].claim.citations if upstream else a.references
            for ref in refs:
                if ref not in c.citations:
                    c.citations.append(ref)
    elif x.fact or x.kind == "fact":
        c.facts[x.id] = x.fact or FinancialFact()
        if task.binding:
            c.bindings[x.id] = task.binding
    return VerificationContext(
        case_id=x.id,
        synthetic=True,
        level=2,
        claim=c,
        evidence=docs,
        profiles=[CertificationProfile(name="report", required=plan)],
        max_repairs=0,
        precision=task.precision,
        aliases=p.aliases,
        require_links=True,
        cutoff=p.cutoff,
        allowed_sources=p.allowed_sources,
        versions=p.versions,
        check_http=p.check_http,
    )


def assess(ctx, task, backend, policies, upstream=None, *, registry_method=False, premises=None):
    upstream = upstream or {}
    derived_ids = {i for i, dep in upstream.items() if dep.claim.calculation}
    t = task.review
    methods = []
    conflicts = []
    calls = []
    semantic = {}
    cid = ctx.claim.id
    required = ctx.profiles[0].required
    # Generate outside Mellea validation callbacks to avoid nested event loops.
    for k in required:
        if k == "F1" or k in t.semantic:
            obj = {"C1": t.method, "C3": t.scenario}.get(k)
            semantic_ctx = ctx
            context = obj.model_dump(mode="json") if obj else {}
            if k != "F1" and premises:
                if any(not proof.certified for proof in premises.values()):
                    semantic[k] = result(k, cid, "UPSTREAM_UNCERTIFIED", status="BLOCKED")
                    continue
                semantic_ctx = ctx.model_copy(deep=True)
                for proof in premises.values():
                    for ref in proof.claim.citations:
                        if ref not in semantic_ctx.claim.citations:
                            semantic_ctx.claim.citations.append(ref)
                context["certified_premises"] = {
                    name: {"text": proof.claim.text, "version": proof.claim.version}
                    for name, proof in premises.items()
                }
            try:
                semantic[k] = judge(
                    semantic_ctx,
                    k,
                    cid,
                    backend if getattr(backend, "available", True) else None,
                    calls,
                    context,
                )
            except RuntimeError:
                semantic[k] = result(k, cid, "MODEL_ERROR", status="SYSTEM_ERROR")

    def det(c, k, key, rows):
        if key in upstream and (
            k == "T4.1"
            or (key in derived_ids and k in ("F2", "F3", "F4", "F5", "F6", "F7"))
        ):
            row = upstream[key].verify(k, key, c.claim.facts[key])
            if row is not None:
                row.evidence_ids = upstream[key].evidence_ids
                return row
        if k == "C1":
            if registry_method and c.claim.calculation and not t.method:
                return calculation(c, k, key, rows)
            if not c.claim.calculation and not (t.method and t.method.analysis):
                return result(k, key, "ANALYSIS_POLICY_REQUIRED")
            return logic(c, k, key, t.method)
        if k == "C3":
            return assumptions(c, k, key, t.scenario, derived_ids=derived_ids)
        if k == "C5":
            return code_check(c, k, key, t.code)
        if k in ("T2", "T6"):
            return records(c, k, key, t.trace if k == "T2" else t.gate, False)
        if k in ("F4", "F7"):
            b = c.claim.bindings.get(key)
            e, src = source_for(c, key)
            if not b or not src or not e.independent or not e.verified_by:
                return result(k, key, "NO_VERIFIED_FACT")
            if b.evidence in policies:
                f = policies[b.evidence]
                return verify(c, k, key, rows, **f)
            fact = c.claim.facts[key]
            field = "concept" if k == "F4" else "scope"
            v = getattr(fact, field)
            if not v or v != getattr(src, field):
                return result(k, key, "DEFINITION_OR_SCOPE_UNCONFIRMED")
            return result(k, key, feedback="Exact match to curated field")
        if k in ("F2", "C2", "C6"):
            derived = c.model_copy(deep=True)
            for name, b in c.claim.bindings.items():
                if b.evidence in policies and name in derived.claim.facts:
                    f = derived.claim.facts[name]
                    f.concept = policies[b.evidence]["labels"].get(f.concept, f.concept)
            return verify(derived, k, key, rows, labels={}, parents={}, scopes={})
        row = evaluate(c, k, key, rows)
        if k == "T1.1" and row.verdict == "PASS":
            absent = sorted(
                {ref.evidence for ref in c.claim.citations} - set(c.evidence)
            )
            if absent:
                return result(k, key, "CITED_SOURCE_UNAVAILABLE", ", ".join(absent))
        return row

    def check(c, k, key, rows):
        if k == "F1":
            s = semantic[k]
            methods.append(s.model_dump())
            return s
        d = det(c, k, key, rows)
        if k == "C2" and c.claim.calculation:
            fid = c.claim.calculation.inputs.get(key)
            if fid in derived_ids:
                d.evidence_ids = upstream[fid].evidence_ids
        methods.append(d.model_dump())
        if k not in semantic:
            return d
        s = semantic[k]
        methods.append(s.model_dump())
        if {s.verdict, d.verdict} == {"PASS", "FAIL"}:
            conflicts.append(k)
        if d.verdict == "FAIL" or d.status != "COMPLETED":
            return d
        if s.status == "SYSTEM_ERROR" or s.verdict == "FAIL":
            return s
        return s if d.verdict == "PASS" else d

    h = certify(ctx, registry=RULES, verifier=check)
    rows = h.attempts[0].results
    if "F1" in semantic and semantic["F1"].verdict == "PASS":
        conflicts.extend(
            "F1/" + r.rule
            for r in rows
            if r.rule in ("F2", "F3", "F4", "F5", "F6", "F7", "C7")
            and r.verdict == "FAIL"
        )
    return h, methods, conflicts, calls
