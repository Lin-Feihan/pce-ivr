"""Shared report understanding and verification planning."""

from collections import defaultdict

from .coverage import review_extraction
from .registry import REGISTRY
from .report import parse_report
from .routing import Task, calculated, dynamic_policy, select_required_checks


BUSINESS_TYPES = {
    "fact": "Fact",
    "transaction": "Fact",
    "calculation": "Calculation",
    "assumption": "Assumption / Forecast",
    "forecast": "Assumption / Forecast",
    "method": "Analysis",
    "judgment": "Analysis",
    "recommendation": "Recommendation",
    "action": "Research Action",
}

_EVIDENCE_FIELDS = {
    "F1": ("passage", "locator"),
    "F2": ("value",),
    "F3": ("entity", "financial_role"),
    "F4": ("concept", "definition"),
    "F5": ("period",),
    "F6": ("unit", "currency", "scale"),
    "F7": ("scope",),
    "T1.1": ("source_identity",),
    "T1.2": ("url", "http_status"),
    "T1.3": ("document",),
    "T1.4": ("passage", "locator"),
    "T3.1": ("document", "version"),
    "T3.2": ("version", "supersedes"),
    "T5.1": ("published",),
    "T5.2": ("source_kind",),
}


def dependency_details(item, items):
    edges = [
        {"upstream_id": cid, "relation": "input", "input_role": role}
        for role, cid in item.inputs.items()
    ]
    edges.extend({"upstream_id": cid, "relation": "premise"} for cid in item.depends)
    for edge in edges:
        cid = edge["upstream_id"]
        basis = item.dependency_basis.get(cid, "unconfirmed")
        edge.update(
            basis=basis,
            status=("unconfirmed" if basis == "unconfirmed" else "linked")
            if cid in items else "missing",
        )
    return edges


def evidence_request(item, source_ids, fields, candidates, *, input_of=()):
    fact = item.fact
    return {
        "claim_id": item.id,
        "source_ids": source_ids,
        "candidate_source_ids": sorted(set(candidates) - set(source_ids)),
        "source_status": "cited" if source_ids else "unconfirmed",
        "entity": fact.entity if fact else None,
        "concept": fact.concept if fact else None,
        "financial_role": fact.role if fact else None,
        "period": fact.period if fact else None,
        "event_time_basis": item.event_time_basis,
        "scope": fact.scope if fact else None,
        "required_fields": sorted(fields),
        "required_as_scenario_input_for": sorted(input_of),
        "reported": {
            "text": item.text,
            "fact": fact.model_dump(mode="json", exclude_none=True) if fact else None,
            "conditions": item.conditions,
        },
        "verification": "Retrieve independently. Reported values and dates are unverified.",
    }


def verification_plan(item, rules, edges, source_ids, request, policy):
    task = policy.tasks.get(item.id, Task())
    spec = REGISTRY.get(item.formula)
    needed = {
        "T2": ("research_trace", task.review.trace),
        "T6": ("approval_record", task.review.gate),
        "C5": ("code_and_inputs", task.review.code),
    }
    requirements = {
        name: "provided" if record is not None else "needed"
        for rule, (name, record) in needed.items() if rule in rules
    }
    constraints = policy.model_dump(mode="json", include={
        "allowed_sources", "cutoff", "versions", "check_http", "approval_required",
    }, exclude_defaults=True)
    return {
        "claim_id": item.id,
        "business_type": BUSINESS_TYPES[item.kind],
        "upstream": edges,
        "checks": rules,
        "cited_source_ids": source_ids,
        "external_evidence_request": request,
        "inherit_upstream_certification": bool(edges),
        "financial_requirements": {
            "formula_id": item.formula,
            "registry_definition": spec.formula if spec else None,
            "definition_source": task.definition_source,
            "missing_input_roles": sorted(spec.inputs.keys() - item.inputs.keys()) if spec else [],
            "method_policy": ("provided" if task.review.method else "needed") if "C1" in rules else None,
            "scenario_policy": ("provided" if task.review.scenario else "needed") if "C3" in rules else None,
        },
        "research_records": requirements,
        "task_constraints": constraints,
    }


def prepare_planning(report, policy, manual, backend, audit):
    """Use the same extraction, catalog and checks for planning and full review."""
    real = policy.mode == "real-report"
    manual = manual or {}
    parsed = parse_report(report, manual) if real else None
    catalog = parsed.catalog if parsed else manual
    lines = parsed.lines if parsed else report.splitlines(keepends=True)
    batch, order, issues = review_extraction(
        lines, policy, catalog, backend, audit, parsed=parsed, manual_ids=manual,
    )
    if real:
        policy = dynamic_policy(policy, batch.items)
    items = {item.id: item for item in batch.items}
    attribution = list(parsed.links(batch.items)) if parsed else []
    by_source = defaultdict(list)
    for citation in parsed.citations if parsed else []:
        for eid in citation.source_ids:
            by_source[eid].append(citation.location())
    source_catalog = [
        {
            "source_id": eid,
            "url": row.get("url"),
            "path": row.get("path"),
            "filing": row.get("filing"),
            "manual": eid in manual,
            "locations": by_source[eid],
        }
        for eid, row in catalog.items()
    ]
    pending = defaultdict(list)
    for link in attribution:
        if link["status"] == "unconfirmed":
            for cid in link["candidate_claim_ids"]:
                pending[cid].append(link)

    graph = {item.id: dependency_details(item, items) for item in batch.items}
    dependency_issues = [
        {"reason": gap["reason"], "claim_id": gap.get("claim")}
        for gap in audit["coverage_gaps"] if gap["reason"] in {
            "duplicate", "invalid_claim_id", "invalid_dependency_basis", "dangling_dependency", "cycle",
        }
    ]
    checks = {
        cid: select_required_checks(items[cid], policy, items, unresolved_citation=bool(pending[cid]))
        for cid in order
    } if not issues else {}
    for cid in checks:
        item = items[cid]
        if real and (
            "unconfirmed" in item.dependency_basis.values()
            or (item.support == "derived" and any(e["basis"] == "unconfirmed" for e in graph[cid]))
            or (item.support == "derived" and not graph[cid])
        ):
            dependency_issues.append({"reason": "unconfirmed_dependency", "claim_id": cid})
            issues.append("UNCONFIRMED_DEPENDENCY:" + cid)

    scenario_inputs = defaultdict(set)
    versioned_inputs = set()
    for cid, rules in checks.items():
        if "T4.1" in rules:
            versioned_inputs.update(
                upstream for upstream in items[cid].inputs.values() if not calculated(items[upstream])
            )
        if "C3" in rules:
            for upstream in items[cid].inputs.values():
                premise = items[upstream]
                if not calculated(premise) and premise.fact and premise.fact.kind != "historical":
                    scenario_inputs[upstream].add(cid)

    requests = []
    plan = []
    for cid, rules in checks.items():
        item = items[cid]
        task = policy.tasks.get(cid, Task())
        source_ids = sorted({ref.evidence for ref in item.references})
        if task.binding:
            source_ids = sorted({*source_ids, task.binding.evidence})
        fields = set()
        for rule in rules:
            # On calculations the F2-family checks target the input claims.
            if calculated(item) and rule in {"F2", "F3", "F4", "F5", "F6", "F7"} and not task.binding:
                continue
            fields.update(_EVIDENCE_FIELDS.get(rule, ()))
        if "F2" in rules and not calculated(item):
            # Matching also needs the accounting concept and the reporting scope.
            fields.update(("concept", "scope"))
            if item.fact and item.fact.unit == "per_share":
                fields.add("share_class")
            if item.fact and item.fact.direction:
                fields.add("direction")
        if cid in versioned_inputs:
            fields.update(("source_identity", "version"))
        if "C3" in rules and task.review.scenario and task.review.scenario.required:
            if not calculated(item) or source_ids:
                fields.update(("scenario_basis", "passage", "locator"))
        if scenario_inputs[cid]:
            fields.update(("scenario_basis", "passage", "locator", "value", "unit"))
        if fields:
            candidates = {eid for link in pending[cid] for eid in link["source_ids"]}
            requests.append(evidence_request(
                item, source_ids, fields, candidates, input_of=scenario_inputs[cid],
            ))
        plan.append(verification_plan(item, rules, graph[cid], source_ids, bool(fields), policy))

    audit["planning"] = {
        "status": "REVIEW_REQUIRED" if issues else "PLANNED",
        "issues": issues.copy(),
        "coverage_status": audit["coverage_status"],
        "claim_table": [
            dict(item.model_dump(mode="json", exclude_none=True), business_type=BUSINESS_TYPES[item.kind])
            for item in batch.items
        ],
        "source_catalog": source_catalog,
        "citation_attribution": attribution,
        "dependency": {
            "topological_order": order,
            "by_claim": graph,
            "issues": dependency_issues,
        },
        "verification_plan": plan,
        "evidence_requests": requests,
    }
    return batch, order, policy, checks, issues
