"""Map Batch 1 plans to versioned verification inputs for a later run."""

from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from .evidence_inputs import collect_external, terms
from .facts import numeric
from .models import Calculation, CalculationPolicy, FinancialFact
from .registry import REGISTRY, definition as registry_definition
from .registry.core import Issue
from .routing import RULES, Task


def _normalized(value):
    return " ".join(value.casefold().split()) if value is not None else None


def _dimensions(fact, aliases):
    entity = fact.get("entity")
    return {
        "entity": _normalized(aliases.get(entity, entity)),
        "concept": _normalized(fact["concept"].replace("_", " ")) if fact.get("concept") else None,
        "financial_role": _normalized(fact.get("role")),
        "period": fact.get("period"),
        "start": fact.get("start"),
        "end": fact.get("end"),
        "scope": _normalized(fact.get("scope")),
        "unit": _normalized(fact.get("unit")),
        "currency": _normalized(fact.get("currency")),
        "share_class": _normalized(fact.get("share_class")),
    }


def _value(fact):
    return numeric(FinancialFact.model_validate(fact)) if fact.get("value") is not None else None


def _match(request, candidate, metadata, source, aliases):
    reported = request["reported"]["fact"] or {}
    fact = candidate["fact"] or {}
    wanted = _dimensions(reported, aliases)
    offered = _dimensions(fact, aliases)
    if wanted["concept"] in {
        _normalized(alias.replace("_", " ")) for alias in candidate.get("concept_aliases", [])
    }:
        wanted["concept"] = offered["concept"]
    same, differences, unknown = [], {}, []
    for key, required in wanted.items():
        observed = offered[key]
        if required is None or observed is None:
            if required is not None or key in request["required_fields"]:
                unknown.append(key)
        elif required == observed:
            same.append(key)
        else:
            differences[key] = {"reported": required, "evidence": observed}
    if reported.get("value") is not None and fact.get("value") is not None:
        # Compare magnitudes in the same unit after normalizing scale. Numerical
        # agreement is never a reason to associate or prioritize an observation.
        comparable = wanted["unit"] == offered["unit"] and wanted["currency"] == offered["currency"]
        values = _value(reported), _value(fact)
        if comparable and None not in values and values[0] != values[1]:
            differences["value"] = {"reported": reported["value"], "evidence": fact["value"]}
    if request.get("event_time_basis") and candidate["event_time_basis"]:
        if _normalized(request["event_time_basis"]) != _normalized(candidate["event_time_basis"]):
            unknown.append("event_time_basis")
    cited = candidate["source_id"] in request["source_ids"]
    concept = wanted["concept"]
    other = offered["concept"]
    unrelated = concept and other and concept != other and not (terms(concept) & terms(other))
    state = (
        "NO_MATCH" if unrelated else
        "CONFLICT" if differences else
        "UNCONFIRMED" if unknown or metadata["missing_fields"] or not cited else "ASSOCIATED"
    )
    return {
        **metadata,
        "status": state,
        "matched_dimensions": same,
        "difference_fields": differences,
        "unconfirmed_dimensions": unknown,
        "event_timing": {
            "reported": request.get("event_time_basis"),
            "evidence": candidate["event_time_basis"],
        },
        "citation": "cited" if cited else "candidate_citation",
        "source_basis": {
            "source_id": candidate["source_id"],
            "url": source["url"],
            "version": candidate["source_version"],
            "sha256": candidate["source_sha256"],
            "locator": candidate["locator"],
        },
    }


def _candidate_disagreements(matches, evidence, aliases):
    grouped = defaultdict(list)
    for match in matches:
        if match["status"] != "NO_MATCH":
            candidate = evidence[match["evidence_id"]]
            fact = candidate["fact"] or {}
            basis = _dimensions(fact, aliases)
            value = _value(fact)
            if value is not None and all(basis[k] for k in ("concept", "entity", "end", "unit")):
                grouped[tuple(basis.items())].append((match["evidence_id"], value))
    return [
        {"field": "value", "evidence_ids": [eid for eid, _ in group]}
        for group in grouped.values() if len({value for _, value in group}) > 1
    ]


def external_mapping(request, retrieval, evidence, sources, aliases):
    if request is None:
        return {"status": "NOT_APPLICABLE", "matches": []}
    matches = [
        _match(request, evidence[row["evidence_id"]], row, sources[sid], aliases)
        for sid, result in retrieval.items() for row in result["candidates"]
    ]
    plausible = [m for m in matches if m["status"] != "NO_MATCH"]
    disagreements = _candidate_disagreements(plausible, evidence, aliases)
    if disagreements or any(m["status"] == "CONFLICT" for m in plausible):
        status = "CONFLICT"
    elif len(plausible) > 1:
        status = "MULTIPLE_CANDIDATES"
    elif plausible:
        status = plausible[0]["status"]
    elif not retrieval or any(
        row["status"] not in {"NO_RELEVANT_PASSAGES", "NO_OBSERVATIONS", "OBSERVATIONS"}
        for row in retrieval.values()
    ):
        status = "UNCONFIRMED"
    else:
        status = "NO_MATCH"
    return {"status": status, "matches": matches, "candidate_disagreements": disagreements}


def _rules(item, plan, task):
    formula = item.formula
    spec = REGISTRY.get(formula)
    if item.kind == "calculation" or formula:
        definition = {
            "status": "ASSOCIATED" if spec else "UNCONFIRMED",
            "id": formula,
            "definition_source": task.definition_source,
            "input_claims": item.inputs,
        }
        if spec:
            calculation = Calculation(
                formula=formula, inputs=item.inputs, result=item.fact or FinancialFact(),
                **task.model_dump(include=set(CalculationPolicy.model_fields)),
            )
            required = spec.inputs
            expression = spec.formula
            try:
                _, required = registry_definition(calculation)
                expression = spec.canonical(calculation)
            except Issue as exc:
                definition.update(status="UNCONFIRMED", reason=exc.code)
            definition.update(
                definition=spec.definition, expression=expression, applicability=spec.limits,
                variant=spec.variant, output_unit=spec.output, period_rule=spec.period,
                input_requirements={k: asdict(v) for k, v in required.items()},
                missing_input_roles=sorted(required.keys() - item.inputs.keys()),
            )
    else:
        definition = {"status": "NOT_APPLICABLE"}
    checks = plan.get("checks", [])
    result = {
        "checks": {key: RULES[key].model_dump(mode="json") for key in checks},
        "formula": definition,
        "analysis_as_reported": item.analysis,
        "assumptions_as_reported": {
            k: v.model_dump(mode="json") for k, v in item.assumptions.items()
        },
    }
    for name, rule in (("method", "C1"), ("scenario", "C3")):
        record = getattr(task.review, name)
        if record is not None and rule == "C3":
            # Existing scenarios can contain expected outcomes. Expose constraints
            # and source pointers only; extraction does not receive task records.
            record_data = record.model_dump(mode="json", exclude={"observed"})
        else:
            record_data = record.model_dump(mode="json") if record is not None else None
        result[name] = {
            "status": ("ASSOCIATED" if record else "UNCONFIRMED") if rule in checks else "NOT_APPLICABLE",
            "policy": record_data,
        }
    return result


def _records(plan, policy, task, authority):
    entries = {}
    kind_by_name = {
        "research_trace": task.review.trace,
        "approval_record": task.review.gate,
        "code_and_inputs": task.review.code,
    }
    for name in plan.get("research_records", {}):
        record = kind_by_name[name]
        supplied = bool(record)
        if supplied and name == "research_trace":
            supplied = bool(record.events)
        if supplied and name == "approval_record":
            supplied = bool(record.records)
        entries[name] = {
            "status": "provided_unverified" if supplied else "missing",
            "record": record.model_dump(mode="json") if record else None,
        }
    if policy.approval_required:
        entries["release_approval"] = {
            "status": "provided_unverified"
            if authority and authority.gate and authority.gate.records else "missing",
            "record": authority.gate.model_dump(mode="json") if authority and authority.gate else None,
        }
    return {
        "status": "associated"
        if entries or plan.get("task_constraints") or policy.required or task.required
        else "not_applicable",
        "records": entries,
        "constraints": plan.get("task_constraints", {}),
        "required_checks": sorted(set(policy.required + task.required)),
    }


def prepare_inputs(
    planning, batch, policy, catalog, backend, *, root=Path("."), fetch=None,
    filings=None, xbrl_root=None, authority=None, resolved=None,
):
    sources, evidence, retrieval = collect_external(
        planning, catalog, backend, root, fetch, filings, xbrl_root, resolved,
    )
    plans = {p["claim_id"]: p for p in planning["verification_plan"]}
    requests = {r["claim_id"]: r for r in planning["evidence_requests"]}
    graph = planning["dependency"]
    claim_inputs = {}
    for item in batch.items:
        cid = item.id
        plan = plans.get(cid, {})
        task = policy.tasks.get(cid, Task())
        upstream = []
        for edge in graph["by_claim"][cid]:
            linked = edge["status"] != "missing"
            upstream.append({
                **edge,
                "claim_version": 0 if linked else None,
                "certification_status": "not_run" if linked else "unavailable",
                "certification_ref": {
                    "claim_id": edge["upstream_id"], "claim_version": 0,
                    "report_version": policy.version,
                } if linked else None,
            })
        claim_inputs[cid] = {
            "planning_status": "planned" if plan else "unconfirmed",
            "claim_version": 0,
            "external_evidence": external_mapping(
                requests.get(cid), retrieval.get(cid, {}), evidence, sources, policy.aliases,
            ) if plan else {"status": "UNCONFIRMED", "matches": []},
            "upstream_claims": upstream,
            "financial_rules": _rules(item, plan, task),
            "research_records_and_constraints": _records(plan, policy, task, authority),
        }
    return {
        "status": "INPUTS_COLLECTED" if planning["status"] == "PLANNED" else "REVIEW_REQUIRED",
        "report_version": policy.version,
        "dependency_issues": graph["issues"],
        "sources": sources,
        "structured_evidence": evidence,
        "retrieval": retrieval,
        "claim_inputs": claim_inputs,
        "model_backend": backend.name,
    }
