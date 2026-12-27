"""Conservative, anchored text patches. Never edit the original report."""

import re

from .engine import repair
from .extraction import locate
from .models import Model, RepairRecord
from .semantic import Span, revise


class Rewrite(Model):
    text: str
    basis: Span


def rewrite(ctx, task, backend, calls, row):
    claim = ctx.claim.model_copy(deep=True)
    anchors = task.review.anchors
    if (
        claim.facts
        or claim.calculation
        or not anchors
        or not all(a.strip() and a in claim.text for a in anchors)
    ):
        return None
    judgment = next(x for x in calls if x["task"] == "F1")
    docs = judgment["payload"]["documents"]
    answer = backend.instruct(
        "Rewrite the claim using only the supplied evidence. Preserve all material conditions, named anchors, qualifications and numbers. Cite one complete source excerpt with its exact offset.",
        {
            "claim": claim.text,
            "documents": docs,
            "preserve": anchors,
            "feedback": row.feedback,
        },
        Rewrite,
    )
    if answer.basis.model_dump() not in judgment["response"][
        "citations"
    ] or not answer.basis.matches(docs):
        return None
    if answer.basis.quote != docs[answer.basis.evidence].strip() or not all(
        a in answer.text for a in anchors
    ):
        return None
    if re.findall(r"[+-]?\d[\d.,]*%?", answer.text) != re.findall(
        r"[+-]?\d[\d.,]*%?", answer.basis.quote
    ):
        return None
    claim.text = answer.text
    claim.version += 1
    return RepairRecord(
        candidate=claim,
        actions=["Grounded rewrite"],
        affected_claims=claim.downstream,
        text_status="REWRITE_PENDING_REVIEW",
    )


def propose(x, h, task, backend, calls):
    rows = h.attempts[0].results
    bad = [r for r in rows if r.verdict == "FAIL"]
    if not bad or any(
        r.status in ("SYSTEM_ERROR", "NOT_EVALUATED") or r.verdict == "UNRESOLVED"
        for r in rows
    ):
        return None
    if len(bad) != 1:
        return None
    r = bad[0]
    ctx = h.request
    y = x.model_copy(deep=True)
    if r.rule == "F1":
        rec = (
            rewrite(ctx, task, backend, calls, r)
            if task.rewrite
            else revise(ctx, r, backend, calls, task.review.anchors)
        )
        if not rec:
            return None
        y.text = rec.candidate.text
        if (
            y.assumptions
            or y.reported_action
            or y.analysis
            or any(a not in y.text for a in y.conditions)
        ):
            return None
    elif r.rule in ("F2", "F6", "C7"):
        if r.rule != "C7" and r.target != x.id:
            return None
        rec = repair(ctx, rows)
        if not rec or not x.fact:
            return None
        new = (
            rec.candidate.calculation.result
            if r.rule == "C7"
            else rec.candidate.facts[x.id]
        )
        if new.scale != x.fact.scale:
            if (
                x.fact.scale == "one"
                or new.scale == "one"
                or x.text.count(x.fact.scale) != 1
            ):
                return None
            y.text = x.text.replace(x.fact.scale, new.scale)
        else:
            pos = locate(x.text, x.fact.value, x.observed)
            if not pos or not new.value:
                return None
            a, b = pos
            y.text = x.text[:a] + new.value + x.text[b:]
            if new.direction != x.fact.direction:
                if not x.fact.direction or y.text.count(x.fact.direction) != 1:
                    return None
                y.text = y.text.replace(x.fact.direction, new.direction)
            if (
                re.search(
                    r"\b(increas|decreas|rose|fell|grew|declin)", y.text, re.IGNORECASE
                )
                and not new.direction
            ):
                return None
        y.fact = new
    else:
        return None
    if (
        y.text == x.text
        or any(c in y.text for c in ("\r", "\n"))
        or y.text.count("|") != x.text.count("|")
    ):
        return None
    rec.candidate.text = y.text
    return y, rec, r


def synchronize(lines, original, items):
    output = lines.copy()
    locations = {}
    for n, line in enumerate(lines):
        cursor = 0
        rendered = ""
        for old in sorted(
            (x for x in original if x.block == n), key=lambda x: x.offset
        ):
            end = old.offset + len(old.text)
            if old.offset < cursor or line[old.offset : end] != old.text:
                raise ValueError("Overlapping or stale anchors")
            rendered += line[cursor : old.offset]
            now = items[old.id]
            locations[old.id] = [n, len(rendered)]
            rendered += now.text
            cursor = end
        output[n] = rendered + line[cursor:]
    for name, (n, i) in locations.items():
        x = items[name]
        if not output[n].startswith(x.text, i) or (
            x.fact and x.fact.value and not locate(x.text, x.fact.value, x.observed)
        ):
            raise ValueError("Report mismatch")
    return "".join(output), locations
