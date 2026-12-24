"""Opt-in extended certification. No model or network client is created."""

from typing import Literal

from pydantic import Field

from .engine import REGISTRY, certify, evaluate, repair
from .finance import Method, Scenario, assumptions, logic
from .models import Model, RuleSpec, VerificationContext, VerificationHistory
from .records import Code, Gate, Trace, code_check, records
from .semantic import Backend, judge, revise


class Review(Model):
    anchors: list[str] = Field(default_factory=list)
    method: Method | None = None
    scenario: Scenario | None = None
    semantic: list[Literal["C1", "C3"]] = Field(default_factory=list)
    code: Code | None = None
    trace: Trace | None = None
    gate: Gate | None = None


class Audit(Model):
    policy: Review
    history: VerificationHistory
    calls: list[dict]
    external_records: list[str]
    manual_review: list[str]
    simulation: bool


def review(
    ctx: VerificationContext,
    policy: Review,
    backend: Backend | None = None,
    *,
    external_records: tuple[Literal["T2", "T6"], ...] = (),
    registry=REGISTRY,
    verifier=evaluate,
    planner=repair,
):
    policy = policy.model_copy(deep=True)
    rules = dict(registry)
    for key in ("F1", "C1", "C3", "C5", "T2", "T6"):
        rules[key] = RuleSpec(
            id=key,
            name=registry[key].name,
            active=True,
            version="pilot-1",
            method="S" if key == "F1" else "H" if key in policy.semantic else "D",
        )
    calls = []

    def check(current, k, t, rows):
        if k == "F1":
            return judge(current, k, t, backend, calls, {})
        if k in ("C1", "C3"):
            if k == "C1":
                spec = policy.method
                r = logic(current, k, t, spec)
            else:
                spec = policy.scenario
                r = assumptions(current, k, t, spec, semantic=k in policy.semantic)
            if k in policy.semantic and r.verdict == "PASS":
                return judge(
                    current, k, t, backend, calls, spec.model_dump(mode="json")
                )
            return r
        if k == "C5":
            return code_check(current, k, t, policy.code)
        if k in ("T2", "T6"):
            return records(
                current,
                k,
                t,
                policy.trace if k == "T2" else policy.gate,
                k in external_records,
            )
        return verifier(current, k, t, rows)

    def plan(current, rows):
        problems = [r for r in rows if r.status != "N/A" and r.verdict != "PASS"]
        if (
            len(problems) == 1
            and problems[0].rule == "F1"
            and problems[0].code == "CONTRADICTION"
        ):
            try:
                return revise(current, problems[0], backend, calls, policy.anchors)
            except RuntimeError:
                return None
        if any(r.rule in ("F1", "C1", "C3", "C5", "T2", "T6") for r in problems):
            return None
        return planner(current, rows)

    h = certify(ctx, registry=rules, verifier=check, planner=plan)
    simulated = ctx.synthetic or (
        backend is not None and backend.name == "scripted-mock"
    )
    h.scope = (
        ("SIMULATION ONLY. " if simulated else "")
        + "Only evaluated requirements for this version. No independent repair evaluation."
    )
    if calls and calls[-1]["task"] == "repair" and "error" in calls[-1]:
        h.stop_reason = "SYSTEM_ERROR"
    manual = [
        r.rule + ":" + r.code
        for r in h.attempts[-1].results
        if r.verdict == "UNRESOLVED" or r.status in ("NOT_EVALUATED", "SYSTEM_ERROR")
    ]
    if h.stop_reason in (
        "REGRESSION_REVIEW",
        "REPAIR_LIMIT",
        "NO_SAFE_REPAIR",
        "SYSTEM_ERROR",
    ):
        manual.append(h.stop_reason)
    if h.repairs:
        manual.append("Independent repair evaluation")
    return Audit(
        policy=policy,
        history=h,
        calls=calls,
        external_records=list(external_records),
        manual_review=manual,
        simulation=simulated,
    )


def load_policy(path, constraints=None):
    """Combine disjoint shared constraints and case observations."""
    import json

    def merge(target, shared):
        for name, value in shared.items():
            if name not in target:
                target[name] = value
            elif isinstance(value, dict) and isinstance(target[name], dict):
                merge(target[name], value)
            else:
                raise ValueError(f"Duplicate policy field: {name}")

    data = json.loads(path.read_bytes())
    if constraints:
        merge(data, json.loads(constraints.read_bytes()))
    return Review.model_validate(data)


def main():
    """Run one local structured review. Scripted replies stay separate from inputs."""
    import argparse
    import json
    from pathlib import Path

    from .semantic import MockBackend

    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("request", type=Path)
    ap.add_argument("policy", type=Path)
    ap.add_argument("--constraints", type=Path)
    ap.add_argument("--mock", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    ctx = VerificationContext.model_validate_json(args.request.read_bytes())
    policy = load_policy(args.policy, args.constraints)
    backend = None
    if args.mock:
        if not ctx.synthetic:
            ap.error("Scripted replies require a synthetic request")
        backend = MockBackend(*json.loads(args.mock.read_bytes()))
    audit = review(ctx, policy, backend)
    with args.out.open("x", encoding="utf8") as stream:
        stream.write(audit.model_dump_json(indent=2))
    print("SIMULATION" if audit.simulation else "REVIEW", audit.history.stop_reason)


if __name__ == "__main__":
    main()
