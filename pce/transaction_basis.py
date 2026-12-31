"""Ground named transaction-date policies in explicit issuer disclosures."""

import re
from datetime import datetime

from .models import Binding, FinancialFact


_DATE = r"(?P<day>[A-Z][a-z]+ \d{1,2}, \d{4}|\d{4}-\d{2}-\d{2})"
_PRICE = r"\$\s*(?P<price>\d[\d,]*(?:\.\d+)?)\s+per share"
_REFERENCE = re.compile(
    r"closing (?:sale |stock )?price of (?:our|the company's) common stock on "
    + _DATE + r", which was the last trading day (?:prior to|before) the announcement"
    r" of [^\n]{8,230}?, was " + _PRICE, re.I,
)
_OFFER = re.compile(
    r"merger agreement that we entered into on " + _DATE
    + r"[^\r\n]{0,900}?each share of our common stock will be converted into "
    r"the right to receive " + _PRICE + r" in cash", re.I,
)


def _dated_prices(doc, issuer, concept):
    text = doc.text
    # The narrow extractor supports issuer-authored US proxy disclosures.
    sec_proxy = doc.source.startswith("https://www.sec.gov/Archives/edgar/data/") and (
        re.search(r"\bSCHEDULE\s+14A\b", text[:9000], re.I) is not None
    )
    if not (doc.kind == "DEFM14A" or sec_proxy) or not issuer or not re.search(
        rf"\b{re.escape(issuer)}\b", text[:9000], re.I,
    ):
        return []
    pattern = _REFERENCE if concept == "unaffected_price" else _OFFER
    answer = []
    for match in pattern.finditer(text):
        if pattern is _REFERENCE and not re.search(rf"\b{re.escape(issuer)}\b", match[0], re.I):
            continue
        day = match["day"]
        try:
            end = datetime.strptime(day, "%Y-%m-%d" if "-" in day else "%B %d, %Y").date()
        except ValueError:
            continue
        fact = FinancialFact(
            entity=issuer, role="target", concept=concept, scope="common_stock",
            unit="per_share", currency="USD", share_class="common_stock",
            period="instant", end=end, value=match["price"].replace(",", ""),
        )
        answer.append((fact, {"offset": match.start(), "quote": match[0]}))
    return answer


def bind_transaction_inputs(items, tasks, docs, sources, policy):
    """Choose a unique disclosed purpose before comparing dates or prices."""
    proofs = {}
    baselines = {}
    repairable = set()
    if policy.reference_price_basis is None:
        return proofs, baselines, repairable
    for item in items.values():
        if item.formula != "premium":
            continue
        task = tasks[item.id]
        configured = task.baseline
        task.baseline = None
        input_id = item.inputs.get("unaffected_price")
        reported = items.get(input_id)
        trace = baselines[item.id] = {
            "requirement": policy.reference_price_basis,
            "reported": str(reported.fact.end) if reported and reported.fact and reported.fact.end else None,
            "configured": str(configured) if configured else None,
            "source_date": None,
            "status": "UNRESOLVED",
        }
        for role in ("unaffected_price", "offer_price"):
            cid = item.inputs.get(role)
            upstream = items.get(cid)
            if not upstream or not upstream.fact or upstream.fact.concept != role:
                continue
            refs = sorted({ref.evidence for ref in upstream.references})
            matched = []
            if refs and all(sid in docs for sid in refs):
                for sid in refs:
                    matched.extend(
                        (sid, fact, locator) for fact, locator in
                        _dated_prices(docs[sid], upstream.fact.entity, role)
                    )
            facts = {(fact.end, fact.value) for _, fact, _ in matched}
            proofs[cid] = {
                "status": "UNIQUE" if len(facts) == 1 else "CONFLICT" if facts else "UNRESOLVED",
                "observations": [
                    dict(locator, source_id=sid, fact=fact.model_dump(mode="json"))
                    for sid, fact, locator in matched
                ],
            }
            if len(facts) != 1:
                if role == "unaffected_price":
                    trace["status"] = proofs[cid]["status"]
                continue
            sid, fact, _ = matched[0]
            bound = tasks[cid].binding
            if bound and (bound.evidence != sid or docs[sid].facts.get(bound.field) != fact):
                proofs[cid]["status"] = "OPERATOR_BINDING_CONFLICT"
                continue
            doc = docs[sid]
            if doc.facts and not (doc.independent and doc.verified_by):
                proofs[cid]["status"] = "UNVERIFIED_STRUCTURED_SOURCE"
                continue
            field = "disclosed:" + role + ":" + fact.entity
            source_version = doc.version or sources[sid].get("sha256")
            if not source_version:
                continue
            # Only the deterministically grounded field is added. Unreviewed
            # model observations remain in the candidate audit.
            docs[sid] = doc.model_copy(update={
                "facts": {**doc.facts, field: fact},
                "independent": True, "verified_by": "Explicit issuer proxy disclosure parser",
                "version": source_version,
            })
            tasks[cid].binding = Binding(
                evidence=sid, field=field, attribution_confirmed=True, used_version=source_version,
            )
            if role == "unaffected_price":
                task.baseline = fact.end
                repairable.add(cid)
                trace.update(
                    source_date=str(fact.end), source_id=sid,
                    reported_matches_source=bool(reported and reported.fact and reported.fact.end == fact.end),
                    status="CONFIGURATION_CONFLICT" if configured and configured != fact.end else "GROUNDED",
                )
    return proofs, baselines, repairable
