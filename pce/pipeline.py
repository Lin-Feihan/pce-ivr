"""Offline report driver. No delivery operation exists."""

import argparse
import json
from pathlib import Path

from .evidence import fetch_https, read_filings, resolve
from .extraction import PROMPT, Extraction, ScriptedBackend, inspect
from .release_policy import Authority, digest, evaluate_release
from .revision import propose_claim_revision, synchronize
from .routing import (
    Dependency,
    Policy,
    Task,
    assess,
    bind_fact,
    dynamic_policy,
    materialize,
    select_required_checks,
)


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
):
    lines = report.splitlines(keepends=True)
    issues = []
    plan = {}
    rounds = []
    edits = []
    rows = []
    version = policy.version
    real = policy.mode == "real-report"
    gaps = []
    checkpoint = None
    audit = {
        "original": report,
        "policy": policy.model_dump(mode="json"),
        "rounds": rounds,
        "edits": edits,
        "plan": plan,
        "calls": backend.calls,
    }

    if real:
        audit["coverage_gaps"] = gaps

    def finish(text):
        if real and gaps:
            issues.append("COVERAGE_GAP")
        audit["final_version"] = version
        binding = digest(
            [
                report,
                audit["policy"],
                audit.get("evidence"),
                audit.get("extraction"),
                audit.get("locations"),
            ]
        )
        final, gate = evaluate_release(
            text,
            version,
            rows,
            plan,
            issues,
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
        batch = backend.instruct(
            PROMPT
            + (
                " Ignore section and list numbering, citation markers and document IDs. "
                "For stated calculations, observed may normalize the expression to input role names."
                if real
                else ""
            ),
            {"blocks": dict(enumerate(lines)), "references": sorted(catalog)},
            Extraction,
        )
        audit["extraction"] = batch.model_dump(mode="json")
        expected = set(policy.tasks)
        if real:
            policy = dynamic_policy(policy, batch.items)
        issues, order = inspect(lines, batch, policy.tasks, gaps=gaps if real else None)
        items = {x.id: x.model_copy(deep=True) for x in batch.items}
        if expected - set(items):
            issues.append("EXPECTED_CLAIM_MISSING")
        if issues:
            return finish(report)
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
            plan[cid] = select_required_checks(x, policy, items)
            if real and x.observed and x.observed not in x.text:
                audit.setdefault("normalized_formulas", {})[cid] = x.observed
            if x.missing:
                if real:
                    gaps.append(
                        {"claim": cid, "reason": "missing_fields", "fields": x.missing}
                    )
                audit.setdefault("missing", {})[cid] = x.missing
        docs, manifest = resolve(ids, catalog, root, fetch, filings)
        if real:
            for cid in order:
                reason = bind_fact(items[cid], policy, docs)
                if reason:
                    audit.setdefault("binding_issues", {})[cid] = reason
        audit["manifest"] = manifest
        audit["evidence"] = {k: v.model_dump(mode="json") for k, v in docs.items()}
        policies = {}
        for k in ids:
            name = catalog.get(k, {}).get("filing")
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
                    x, items, versions[cid], policy, docs, plan[cid], upstream
                )
                h, parts, cl, calls = assess(
                    ctx, tasks[cid], backend, policies, upstream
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
                    items[cid], h, tasks[cid], backend, calls, real=real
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
    args = ap.parse_args()
    root = args.folder

    def read(name):
        return json.loads((root / name).read_bytes())

    report = (root / "report.md").read_bytes().decode()
    policy = Policy.model_validate(read("policy.json"))
    if args.mode:
        policy.mode = args.mode
    final, audit, gate = run_report_review(
        report,
        policy,
        read("sources.json"),
        ScriptedBackend(read("mock.json")),
        root=root,
        fetch=fetch_https if args.https else None,
        filings=read_filings(args.xbrl, Path("examples/xbrl/registry.json"))
        if args.xbrl
        else None,
        authority=Authority.model_validate_json(args.authority.read_bytes())
        if args.authority
        else None,
    )
    args.out.mkdir(parents=True, exist_ok=False)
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
