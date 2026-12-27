"""Fixed profile planning, Mellea dispatch, decisions and version history."""

import sys
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import uuid4

from mellea import MelleaSession
from mellea.backends.dummy import DummyBackend
from mellea.core import ModelOutputThunk, Requirement, ValidationResult
from mellea.stdlib.context.chat import ChatContext

from .calc import calculation, roles
from .facts import direction, fact, number, result, source_for
from .models import (
    Attempt,
    CertificationResult,
    RepairRecord,
    RuleSpec,
    VerificationHistory,
)
from .registry import REGISTRY as FINANCIAL
from .trace import sources, trace

NAMES = {}
for group, names in {
    "F": "Source support|Value|Entity|Accounting concept|Period|Unit|Reporting scope",
    "C": "Financial logic|Inputs|Assumptions|Formulas|Code|Accounting consistency|Numerical results",
    "T": "Evidence links|Research steps|Source versions|Input versions|Task constraints|Required approvals",
}.items():
    NAMES.update({group + str(i): n for i, n in enumerate(names.split("|"), 1)})
NAMES.update(
    {
        "T1.1": "Citation coverage",
        "T1.2": "Recorded HTTP access",
        "T1.3": "Document identity",
        "T1.4": "Literal offset",
        "T3.1": "Requested version",
        "T3.2": "Revision consistency",
        "T4.1": "Input version",
        "T5.1": "Public availability",
        "T5.2": "Source class",
        "C7.1": "Reported arithmetic",
    }
)
ACTIVE = [
    "F3",
    "F5",
    "F6",
    "F2",
    "T1.1",
    "T1.2",
    "T1.3",
    "T1.4",
    "T3.1",
    "T3.2",
    "T4.1",
    "T5.1",
    "T5.2",
    "C2",
    "C4",
    "C6",
    "C7.1",
    "C7",
]
DEPS = {
    "F2": ["F3", "F5", "F6"],
    "C2": ["F2", "T4.1"],
    "C7": ["C2", "C6"],
    "C7.1": ["C4"],
}
ORDER = ACTIVE + [
    x for x in NAMES if x not in ACTIVE and x not in ("T1", "T3", "T4", "T5")
]
ORDER.remove("C3")
ORDER.insert(ORDER.index("C7"), "C3")
REGISTRY = {
    k: RuleSpec(
        id=k,
        name=NAMES[k],
        dependencies=DEPS.get(k, []),
        active=k in ACTIVE,
        method="D" if k in ACTIVE else "DEFERRED",
    )
    for k in ORDER
}


def expand(ids, registry=REGISTRY):
    selected = set()
    for k in ids:
        if k not in NAMES:
            raise ValueError("Unknown rule " + k)
        if k in registry:
            selected.add(k)
        else:
            selected.update(r for r in ACTIVE if r.startswith(k + "."))
    for k in reversed(registry):
        if k in selected:
            selected.update(registry[k].dependencies)
    return [k for k in registry if k in selected]


def targets(ctx, k, registry=REGISTRY):
    c = ctx.claim
    if k == "F1" and registry[k].active:
        return [c.id]
    if k.startswith("F") and registry[k].active:
        return sorted(set(c.facts) | set(c.bindings)) or ["?"]
    if k == "C2" and c.calculation:
        return roles(c.calculation) or ["?"]
    if k == "T4.1" and c.calculation:
        return sorted(set(c.calculation.inputs.values())) or ["?"]
    if k in ("T1.2", "T1.3", "T1.4"):
        return [str(i) for i in range(len(c.citations))] or ["?"]
    if k.startswith(("T3.", "T5.")):
        return sources(ctx) or ["?"]
    return [c.id]


def evaluate(ctx, k, t, rows):
    if not ctx.claim.calculation and k in ("C1", "C5"):
        return result(k, t, "NO_CALCULATION", status="N/A")
    if k not in ACTIVE:
        return result(k, t, "DEFERRED", status="NOT_EVALUATED")
    if (k.startswith("C") or k == "T4.1") and not ctx.claim.calculation:
        return result(k, t, "NO_CALCULATION", status="N/A")
    if k.startswith("F"):
        if t not in ctx.claim.facts:
            return result(k, t, "STRUCTURED_FACT_REQUIRED")
        return fact(ctx, t, k, rows)
    if k.startswith("C"):
        return calculation(ctx, k, t, rows)
    return trace(ctx, k, t)


def validate(ctx, plan, verifier=evaluate, registry=REGISTRY):
    # One independent target per callback; earlier results are visible only after validation.
    rows = []
    session = MelleaSession(DummyBackend(None), ctx=ChatContext())
    payload = ctx.claim.model_dump_json()
    for k in plan:
        for t in targets(ctx, k, registry):
            saved = []

            def callback(context, k=k, t=t, saved=saved):
                if context.last_output().value != payload:
                    raise ValueError("Wrong version")
                row = verifier(ctx, k, t, rows)
                saved.append(row)
                return ValidationResult(
                    row.verdict == "PASS", reason=row.code + " " + row.feedback
                )

            try:
                req = Requirement(k + " " + NAMES[k], validation_fn=callback)
                (native,) = session.validate([req], output=ModelOutputThunk(payload))
                (row,) = saved
                if (
                    native.error
                    or bool(native) != (row.verdict == "PASS")
                    or native.reason != row.code + " " + row.feedback
                ):
                    raise RuntimeError("Adapter mismatch")
                row.native_bool = bool(native) if row.status == "COMPLETED" else None
            except Exception as exc:  # noqa: BLE001 - isolate each rule failure
                row = result(
                    k,
                    t,
                    "TECHNICAL_ERROR",
                    type(exc).__name__ + ": " + str(exc),
                    status="SYSTEM_ERROR",
                )
            ids = sources(ctx)
            if k == "F1" and registry[k].active:
                ids = row.evidence_ids
            elif k.startswith("F") or k == "T4.1" or k == "C2":
                binding = ctx.claim.bindings.get(
                    ctx.claim.calculation.inputs.get(t)
                    if k == "C2" and ctx.claim.calculation
                    else t
                )
                ids = [binding.evidence] if binding else []
            elif k.startswith(("T3.", "T5.")):
                ids = [t]
            elif k in ("T1.2", "T1.3", "T1.4") and t != "?":
                ids = [ctx.claim.citations[int(t)].evidence]
            ids = row.evidence_ids or ids
            row.evidence_ids = ids
            row.extraction_method = sorted(
                {ctx.claim.extraction}
                | {ctx.evidence[i].extraction for i in ids if i in ctx.evidence}
            )
            if row.status != "COMPLETED":
                row.decision_method = "NONE"
            rows.append(row)
    return rows


def decide(rows, required):
    scope = [r for r in rows if r.rule in required and r.status != "N/A"]
    done = [r for r in scope if r.status == "COMPLETED"]
    failed = [r.rule + ":" + r.target for r in scope if r.verdict == "FAIL"]
    missing = set(required) - {r.rule for r in rows}
    incomplete = any(r.status in ("SYSTEM_ERROR", "NOT_EVALUATED") for r in scope)
    decision = (
        "REJECTED"
        if failed
        else "SUSPENDED"
        if missing or incomplete or not done
        else "UNRESOLVED"
        if any(r.verdict == "UNRESOLVED" for r in scope)
        else "SUSPENDED"
        if len(scope) != len(done)
        else "CERTIFIED"
    )
    return CertificationResult(
        issues=sorted({root for r in scope if r.verdict == "FAIL" for root in r.root}),
        decision=decision,
        required=required,
        failed=failed,
        completed=[r.rule + ":" + r.target for r in done],
        uncovered=sorted(missing)
        + [r.rule + ":" + r.target for r in scope if r.status != "COMPLETED"],
    )


def repair(ctx, rows):
    c = ctx.claim.model_copy(deep=True)
    actions = []
    if any(
        r.status == "SYSTEM_ERROR"
        or (
            r.rule.startswith("T")
            and r.status != "N/A"
            and r.verdict != "PASS"
            and r.code != "WRONG_OFFSET"
        )
        for r in rows
    ):
        return None
    for r in rows:
        if r.verdict != "FAIL":
            continue
        key = r.target
        if r.rule == "F2" and r.expected is not None:
            if not ctx.claim.bindings[key].attribution_confirmed:
                continue
            f = c.facts[key]
            f.value = r.expected
            if f.direction:
                f.direction = direction(number(r.expected))
        elif r.code == "SCALE_MISMATCH":
            e, s = source_for(ctx, key)
            f = c.facts[key]
            if (
                not f.concept
                or not f.scope
                or f.approximate
                or s.approximate
                or f.role != s.role
                or not f.entity
                or not f.period
                or not f.end
                or not ctx.claim.bindings[key].attribution_confirmed
            ):
                continue
            if any(
                x.rule in ("F3", "F5") and x.target == key and x.verdict != "PASS"
                for x in rows
            ):
                continue
            f.scale = s.scale
        elif r.rule == "C7" and r.expected is not None:
            spec = FINANCIAL.get(c.calculation.formula)
            if (
                not spec
                or not spec.repair
                or any(
                    x.rule in ("C1", "C3", "C4", "C5") and x.verdict == "FAIL"
                    for x in rows
                )
            ):
                continue
            if number(r.expected) is None:
                continue
            if not spec.allow_unobserved_repair and not any(
                x.rule == "C4" and x.verdict == "PASS" for x in rows
            ):
                continue
            f = c.calculation.result
            f.value = r.expected
            if f.direction:
                f.direction = direction(number(r.expected))
        elif r.code == "WRONG_OFFSET":
            ref = c.citations[int(key)]
            e = ctx.evidence[ref.evidence]
            if (
                not e.verified_by
                or not e.document
                or ref.document != e.document
                or e.text.count(ref.quote) != 1
            ):
                continue
            ref.offset = e.text.index(ref.quote)
        else:
            continue
        actions.append(r.rule + ":" + key + " " + r.code)
    if not actions or c == ctx.claim:
        return None
    c.version += 1
    return RepairRecord(actions=actions, candidate=c, affected_claims=c.downstream)


def certify(request, *, verifier=evaluate, planner=repair, registry=REGISTRY):
    """Certify a copy. Optional extensions must never receive held-out labels."""
    if version("mellea") != "0.9.0":
        raise RuntimeError("Revalidate the adapter before changing Mellea versions.")

    def scope(ids):
        # Skip prerequisites of inapplicable calculations, never count them as passes.
        if request.claim.calculation is not None:
            if "C7" in ids and any(
                i in request.claim.bindings
                and request.claim.facts[i].kind != "historical"
                for i in request.claim.calculation.inputs.values()
                if i in request.claim.facts
            ):
                ids = [*ids, "C3"]
            return expand(ids, registry)
        return list(
            dict.fromkeys(
                r
                for k in ids
                for r in (
                    [k]
                    if k.startswith("C") and k in registry
                    else expand([k], registry)
                )
            )
        )

    profiles = {p.name: scope(p.required) for p in request.profiles}
    plan = [
        k
        for k in registry
        if k in scope([x for p in request.profiles for x in p.required + p.optional])
    ]
    h = VerificationHistory(
        run_id=str(uuid4()),
        timestamp=datetime.now(UTC),
        runtime={
            "python": sys.version.split()[0],
            "mellea": version("mellea"),
            "engine": "1.0",
        },
        request=request.model_copy(deep=True),
        rules=[registry[k] for k in plan],
    )
    ctx = request.model_copy(deep=True)
    for i in range(request.max_repairs + 1):
        rows = validate(ctx, plan, verifier, registry)
        h.final = {n: decide(rows, ids) for n, ids in profiles.items()}
        h.attempts.append(Attempt(claim=ctx.claim, results=rows, decisions=h.final))
        if any(r.status == "SYSTEM_ERROR" for r in rows):
            h.stop_reason = "SYSTEM_ERROR"
            break
        if i:
            old = {
                (x.rule, x.target)
                for x in h.attempts[-2].results
                if x.verdict == "PASS"
            }
            if any((r.rule, r.target) in old and r.verdict != "PASS" for r in rows):
                h.stop_reason = "REGRESSION_REVIEW"
                break
        if not any(d.decision == "REJECTED" for d in h.final.values()):
            h.stop_reason = (
                "CERTIFIED"
                if all(d.decision == "CERTIFIED" for d in h.final.values())
                else "REVIEW_REQUIRED"
            )
            break
        if i == request.max_repairs:
            h.stop_reason = "REPAIR_LIMIT"
            break
        required = {k for ids in profiles.values() for k in ids}
        record = planner(
            ctx,
            [
                r
                for r in rows
                if r.rule in required
                or r.rule.startswith("T")
                or r.rule in ("C1", "C3", "C4", "C5")
            ],
        )
        if not record:
            h.stop_reason = "NO_SAFE_REPAIR"
            break
        h.repairs.append(record)
        h.repair_rounds += 1
        ctx.claim = record.candidate.model_copy(deep=True)
    return h
