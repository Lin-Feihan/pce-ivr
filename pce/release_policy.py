"""Simulation-only report release decisions over frozen artifacts."""

import json
from hashlib import sha256
from types import SimpleNamespace

from pydantic import AwareDatetime, Field

from .models import Model
from .records import Approval, Gate, records


class Acceptance(Approval):
    reason: str
    item: str


class Authority(Model):
    as_of: AwareDatetime
    created: AwareDatetime
    advisors: list[str]
    decisions: list[Acceptance] = Field(default_factory=list)
    gate: Gate | None = None


def digest(data):
    return sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def evaluate_release(
    report,
    version,
    rows,
    expected,
    issues,
    authority=None,
    approval_required=False,
    binding=None,
):
    blockers = list(issues)
    unresolved = {}
    seen = set()
    for r in rows:
        key = json.dumps(
            [r["claim"], r["version"], r["rule"], r["target"]], separators=(",", ":")
        )
        seen.add((r["claim"], r["rule"]))
        if r["status"] != "COMPLETED" or r["verdict"] not in ("PASS", "UNRESOLVED"):
            blockers.append(key + " " + (r["verdict"] or r["status"]))
        elif r["verdict"] == "UNRESOLVED":
            unresolved[key] = r["feedback"]
            if r["rule"] == "T6":
                blockers.append("Mandatory approval unverified")
    if (
        not expected
        or not rows
        or not report.strip()
        or any(
            not rules or any((cid, k) not in seen for k in rules)
            for cid, rules in expected.items()
        )
    ):
        blockers.append("INCOMPLETE_PLAN")
    if unresolved:
        report += (
            "\n\n## Unresolved checks\n\n"
            + "\n".join(
                "- " + k + " " + v.replace("\n", " ") for k, v in unresolved.items()
            )
            + "\n"
        )
    snapshot = digest([report, version, rows, expected, approval_required, binding])
    pending = []
    accepted = []
    for key in unresolved:
        matches = (
            []
            if not authority
            else [
                a
                for a in authority.decisions
                if a.item == key
                and a.claim == snapshot
                and a.version == version
                and a.scope == "accept_uncertainty"
                and a.time <= authority.as_of
            ]
        )
        last = max(matches, key=lambda a: a.time, default=None)
        if (
            not last
            or not last.actor.strip()
            or last.actor not in authority.advisors
            or not last.reason.strip()
            or last.time < authority.created
            or last.decision != "approved"
            or (last.expires and last.expires <= authority.as_of)
            or sum(a.time == last.time for a in matches) != 1
        ):
            pending.append(key)
        else:
            accepted.append(key)
    if approval_required:
        g = authority.gate if authority else None
        if (
            not g
            or g.scope != "publish"
            or g.as_of != authority.as_of
            or g.created != authority.created
        ):
            pending.append("T6")
        else:
            ctx = SimpleNamespace(claim=SimpleNamespace(id=snapshot, version=version))
            r = records(ctx, "T6", snapshot, g, True)
            if r.verdict == "FAIL":
                blockers.append(r.code)
            elif r.verdict != "PASS":
                pending.append("T6")
    decision = (
        "WITHHELD"
        if blockers
        else "PENDING_REVIEW"
        if pending
        else "AUTHORIZED_WITH_DISCLOSURE"
        if unresolved
        else "AUTHORIZED"
    )
    return report, {
        "mode": "SIMULATION",
        "delivery_permitted": False,
        "decision": decision,
        "snapshot": snapshot,
        "binding": binding,
        "report_version": version,
        "blockers": blockers,
        "pending": pending,
        "accepted": accepted,
        "disclosures": unresolved,
        "authority": authority.model_dump(mode="json") if authority else None,
    }
