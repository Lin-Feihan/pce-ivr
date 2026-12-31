"""Offline report driver. No delivery operation exists."""

import argparse
import json
from pathlib import Path

from .evidence import fetch_https, read_filings, resolve
from .extraction import MelleaBackend, ScriptedBackend
from .models import Precision
from .planning import prepare_planning
from .release_policy import Authority, digest, evaluate_release
from .revision import propose_claim_revision, synchronize
from .routing import (
    Dependency,
    Policy,
    Task,
    assess,
    bind_fact,
    materialize,
    select_required_checks,
)
from .transaction_basis import bind_transaction_inputs
from .verification_inputs import prepare_inputs


def run_report_planning(report, policy, backend, catalog=None):
    audit = {"original": report, "calls": backend.calls}
    prepare_planning(report, policy, catalog, backend, audit)
    return audit


def run_report_review(
    report,
    policy,
    catalog,
    backend,
    *,
    root=Path("."),
    fetch=None,
    filings=None,
    authority=None,
    inputs_only=False,
    xbrl_root=None,
    claim_driven=False,
):
    lines = report.splitlines(keepends=True)
    issues = []
    plan = {}
    rounds = []
    edits = []
    rows = []
    version = policy.version
    real = policy.mode == "real-report"
    checkpoint = None
    baselines = {}
    date_repairs = set()
    audit = {
        "original": report,
        "policy": policy.model_dump(mode="json"),
        "rounds": rounds,
        "edits": edits,
        "plan": plan,
        "calls": backend.calls,
    }

    def finish(text):
        audit["final_version"] = version
        binding = digest(
            [
                report,
                audit["policy"],
                audit.get("evidence"),
                audit.get("extraction"),
                audit.get("coverage_status"),
                audit.get("locations"),
                *([audit.get("verification_inputs"), baselines] if claim_driven else []),
            ]
        )
        final, gate = evaluate_release(
            text,
            version,
            rows,
            plan,
            issues + [
                "C2_BASELINE_CONFIGURATION_CONFLICT:" + cid
                for cid, basis in baselines.items() if basis["status"] == "CONFIGURATION_CONFLICT"
            ],
            authority,
            policy.approval_required,
            binding,
        )
        audit["stop"] = audit.get("stop", "INCOMPLETE")
        audit["execution_snapshot"] = gate["snapshot"]
        if issues:
            audit["stop"] = "REVIEW_REQUIRED"
        audit["issues"] = issues
        return final, audit, gate

    def rollback():
        nonlocal version, rows
        if checkpoint is None:
            return finish(report)
        text, version, rows, locations, count, verified = checkpoint
        audit["locations"] = locations
        audit["discarded_edits"] = edits[count:]
        del edits[count:]
        audit["discarded_rounds"] = rounds[verified:]
        del rounds[verified:]
        return finish(text)

    try:
        batch, order, policy, checks, issues = prepare_planning(
            report, policy, catalog, backend, audit
        )
        resolved = {}
        if inputs_only or claim_driven:
            audit["verification_inputs"] = prepare_inputs(
                audit["planning"], batch, policy, catalog, backend,
                root=root, fetch=fetch, filings=filings, xbrl_root=xbrl_root,
                authority=authority,
                resolved=resolved,
            )
        if inputs_only:
            return report, audit, None
        if issues:
            return finish(report)
        plan.update(checks)
        items = {x.id: x.model_copy(deep=True) for x in batch.items}
        ids = set()
        tasks = {}
        for cid in order:
            x = items[cid]
            t = tasks[cid] = (
                policy.tasks[cid]
                if real
                else policy.tasks.get(cid, Task()).model_copy(deep=True)
            )
            if x.analysis and t.review.method:
                if t.review.method.analysis and t.review.method.analysis != x.analysis:
                    issues.append("METHOD_CONFLICT:" + cid)
                t.review.method.analysis = x.analysis
            if x.assumptions and t.review.scenario:
                for name, observed in x.assumptions.items():
                    old = t.review.scenario.observed.get(name)
                    if old is not None and old != observed:
                        issues.append("ASSUMPTION_CONFLICT:" + cid)
                    else:
                        t.review.scenario.observed[name] = observed
            ids.update(ref.evidence for ref in x.references)
            if t.binding:
                ids.add(t.binding.evidence)
                if t.binding.evidence not in [ref.evidence for ref in x.references]:
                    issues.append("UNREFERENCED_BINDING:" + cid)
            if (
                x.kind in ("assumption", "forecast")
                and x.fact
                and x.fact.kind != x.kind
            ):
                issues.append("INPUT_KIND_CONFLICT:" + cid)
            if real and x.observed and x.observed not in x.text:
                audit.setdefault("normalized_formulas", {})[cid] = x.observed
        # Planning may discover URLs. Only operator-supplied entries are
        # eligible for resolution by the existing financial pipeline.
        if claim_driven:
            docs, manifest = resolved["docs"], resolved["manifest"]
            filings = resolved["filings"]
            discovered, baselines, date_repairs = bind_transaction_inputs(
                items, tasks, docs, audit["verification_inputs"]["sources"], policy,
            )
            audit["verification_inputs"]["grounded_transaction_fields"] = discovered
            audit["verification_inputs"]["baseline_comparison"] = baselines
            for cid, x in items.items():
                if not x.formula:
                    continue
                task = tasks[cid]
                fact = x.fact
                if (
                    not task.precision and fact and fact.value and "." in fact.value
                    and fact.disclosed_places == len(fact.value.rsplit(".", 1)[1])
                ):
                    task.precision[x.formula] = Precision(mode="half_up", places=fact.disclosed_places)
        else:
            docs, manifest = resolve(ids, catalog or {}, root, fetch, filings)
        audit["manifest"] = manifest
        audit["evidence"] = {k: v.model_dump(mode="json") for k, v in docs.items()}
        policies = {}
        for k in ids:
            name = (catalog or {}).get(k, {}).get("filing")
            if name and name in (filings or {}):
                f = filings[name]
                labels = {v["role"]: v["role"] for v in f["taxonomy"].values()}
                labels.update({q: v["role"] for q, v in f["taxonomy"].items()})
                labels.update(f["policy"]["aliases"])
                policies[k] = {
                    "labels": labels,
                    "parents": f["policy"]["parents"],
                    "scopes": f["policy"]["scopes"],
                }
        if real:
            for cid in order:
                reason = bind_fact(items[cid], policy, docs, policies if claim_driven else None)
                if reason:
                    audit.setdefault("binding_issues", {})[cid] = reason
        if any(
            m["status"] in ("DIGEST_MISMATCH", "EXTRACTION_ERROR")
            for m in manifest.values()
        ):
            issues.append("SOURCE_ERROR")
        versions = dict.fromkeys(order, 0)
        seen = {k: {items[k].text} for k in order}
        passed = set()
        while True:
            checks = {}
            histories = {}
            # Rebuild proofs in topological order after every edit. No claim can
            # reuse a prior round's certification or supply its own proof.
            proofs = {}
            rows = []
            conflicts = []
            for cid in order:
                x = items[cid]
                upstream = {i: proofs[i] for i in x.inputs.values()}
                ctx = materialize(
                    x, items, versions[cid], policy, docs, plan[cid], upstream,
                    extraction=(
                        "scripted Mellea instruct" if backend.name == "scripted-mock" else backend.name
                    ),
                )
                h, parts, cl, calls = assess(
                    ctx, tasks[cid], backend, policies, upstream, registry_method=claim_driven,
                    premises={i: proofs[i] for i in x.depends} if claim_driven else None,
                )
                histories[cid] = (h, calls)
                proofs[cid] = Dependency.from_history(
                    h,
                    versions[cid],
                    [*upstream.values(), *(proofs[i] for i in x.depends)],
                )
                conflicts.extend(cid + ":" + k for k in cl)
                checks[cid] = {
                    "history": h.model_dump(mode="json"),
                    "methods": parts,
                    "conflicts": cl,
                    "calls": calls,
                    "input_versions": {
                        i: versions[i] for i in [*x.inputs.values(), *x.depends]
                    },
                }
                if cid in baselines:
                    upstream_id = x.inputs.get("unaffected_price")
                    observed = items[upstream_id].fact if upstream_id in items else None
                    checks[cid]["C2_baseline"] = dict(
                        baselines[cid], current_report_date=str(observed.end)
                        if observed and observed.end else None,
                    )
                for r in h.attempts[0].results:
                    rows.append(
                        dict(claim=cid, version=versions[cid], **r.model_dump())
                    )
            if real:
                for cid, check in checks.items():
                    results = check["history"]["attempts"][0]["results"]
                    check["executed"] = sorted(
                        {r["rule"] for r in results if r["status"] == "COMPLETED"}
                    )
                    check["unverified"] = [
                        {
                            k: r[k]
                            for k in (
                                "rule",
                                "target",
                                "status",
                                "verdict",
                                "code",
                                "feedback",
                            )
                        }
                        for r in results
                        if r["status"] != "COMPLETED" or r["verdict"] == "UNRESOLVED"
                    ]
            rounds.append({"version": version, "checks": checks})
            if claim_driven:
                rounds[-1]["verification_plan"] = plan.copy()
            now = {
                (r["claim"], r["rule"], r["target"])
                for r in rows
                if r["verdict"] == "PASS"
            }
            for cid in order:
                for upstream in items[cid].depends:
                    if not proofs[upstream].certified:
                        rows.append(
                            {
                                "claim": cid,
                                "version": versions[cid],
                                "rule": "dependency",
                                "target": upstream,
                                "status": "BLOCKED",
                                "verdict": None,
                                "feedback": "Uncertified analytical dependency",
                            }
                        )
            rounds[-1]["dependencies"] = [r for r in rows if r["rule"] == "dependency"]
            if passed - now:
                issues.append("REGRESSION_REVIEW")
            if conflicts:
                issues.append("CONFLICT:" + ",".join(conflicts))
            if any(r["status"] == "SYSTEM_ERROR" for r in rows):
                issues.append("SYSTEM_ERROR")
            if issues:
                break
            # A later claim may still need repair. Only checkpoint if every
            # edited claim and its upstream proofs survived this full pass.
            if not edits or all(proofs[e["claim"]].certified for e in edits):
                text, locations = synchronize(lines, batch.items, items, real=real)
                checkpoint = (text, version, rows, locations, len(edits), len(rounds))
            changed = False
            for cid in order:
                h, calls = histories[cid]
                if (
                    h.final["report"].decision != "REJECTED"
                    or versions[cid] >= policy.rounds
                ):
                    continue
                patch = propose_claim_revision(
                    items[cid], h, tasks[cid], backend, calls,
                    real=real, grounded_date=cid in date_repairs,
                )
                if not patch:
                    continue
                new, record, trigger = patch
                if new.text in seen[cid]:
                    issues.append("REPEATED_CANDIDATE")
                    break
                seen[cid].add(new.text)
                edits.append(
                    {
                        "claim": cid,
                        "previous": items[cid].model_dump(mode="json"),
                        "trigger": trigger.model_dump(),
                        "repair": record.model_dump(mode="json"),
                    }
                )
                items[cid] = new
                if claim_driven:
                    pending = any(
                        link["status"] == "unconfirmed" and cid in link["candidate_claim_ids"]
                        for link in audit["planning"]["citation_attribution"]
                    )
                    new_checks = select_required_checks(new, policy, items, unresolved_citation=pending)
                    if new_checks != plan[cid]:
                        issues.append("VERIFICATION_PLAN_CHANGED:" + cid)
                        rounds[-1]["proposed_checks"] = {cid: new_checks}
                        break
                versions[cid] += 1
                version += 1
                passed = now
                changed = True
                break
            if not changed:
                break
        audit["stop"] = (
            "REVIEW"
            if issues
            else "REPAIR_LIMIT"
            if any(
                r["verdict"] == "FAIL" and versions[r["claim"]] >= policy.rounds
                for r in rows
            )
            else "NO_SAFE_REPAIR"
            if any(r["verdict"] == "FAIL" for r in rows)
            else "REVIEW_REQUIRED"
            if any(r["verdict"] != "PASS" for r in rows)
            else "VALIDATED"
        )
        if any(not proofs[e["claim"]].certified for e in edits):
            issues.append("UNCONFIRMED_REVISION")
        if issues:
            return rollback()
        revised, audit["locations"] = synchronize(lines, batch.items, items, real=real)
        return finish(revised)
    except Exception as exc:  # noqa: BLE001 - deny delivery on any failed stage
        if inputs_only:
            raise
        issues.append("PIPELINE_ERROR:" + type(exc).__name__ + ":" + str(exc))
        return rollback()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--authority", type=Path)
    ap.add_argument("--https", action="store_true")
    ap.add_argument("--xbrl", type=Path)
    ap.add_argument("--mode", choices=["strict", "real-report"])
    stage = ap.add_mutually_exclusive_group()
    stage.add_argument("--planning-only", action="store_true")
    stage.add_argument("--inputs-only", action="store_true")
    stage.add_argument("--claim-driven", action="store_true")
    ap.add_argument("--live", action="store_true", help="Use the configured Mellea model")
    args = ap.parse_args()
    root = args.folder

    def read(name):
        return json.loads((root / name).read_bytes())

    report_file = root / "report.md"
    if not report_file.exists():
        report_file = root / "report.txt"
    report = report_file.read_bytes().decode("utf-8-sig")
    policy = (
        Policy.model_validate(read("policy.json"))
        if (root / "policy.json").exists() or not (args.planning_only or args.inputs_only or args.claim_driven)
        else Policy(mode="real-report")
    )
    if args.mode:
        policy.mode = args.mode
    catalog = (
        read("sources.json")
        if (root / "sources.json").exists() or (
            policy.mode == "strict" and not (args.planning_only or args.inputs_only or args.claim_driven)
        )
        else {}
    )
    backend = MelleaBackend.from_environment() if args.live else ScriptedBackend(read("mock.json"))
    if args.planning_only:
        audit = run_report_planning(report, policy, backend, catalog)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "planning.json").write_text(
            json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print("PLANNING", audit["planning"]["status"])
        return
    final, audit, gate = run_report_review(
        report,
        policy,
        catalog,
        backend,
        root=root,
        fetch=fetch_https if args.https else None,
        filings=read_filings(args.xbrl, Path("examples/xbrl/registry.json"))
        if args.xbrl and not (args.inputs_only or args.claim_driven)
        else None,
        authority=Authority.model_validate_json(args.authority.read_bytes())
        if args.authority
        else None,
        inputs_only=args.inputs_only,
        xbrl_root=args.xbrl,
        claim_driven=args.claim_driven,
    )
    args.out.mkdir(parents=True, exist_ok=False)
    if args.inputs_only:
        (args.out / "verification_inputs.json").write_text(
            json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print("VERIFICATION INPUTS", audit["verification_inputs"]["status"])
        return
    for name, data in [
        ("original.md", report),
        ("revised.md", final),
        ("verification.json", audit),
        ("release_decision.json", gate),
    ]:
        (args.out / name).write_bytes(
            (
                data
                if isinstance(data, str)
                else json.dumps(data, indent=2, ensure_ascii=False)
            ).encode()
        )
    print("SIMULATION", gate["decision"], gate["blockers"])


if __name__ == "__main__":
    main()
