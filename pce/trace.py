"""Local trace checks. HTTP observations are supplied, never fetched."""

from .facts import result


def sources(ctx):
    c = ctx.claim
    return sorted(
        {r.evidence for r in c.citations} | {b.evidence for b in c.bindings.values()}
    )


def trace(ctx, rule, key):
    c = ctx.claim

    def out(*a, **kw):
        return result(rule, key, *a, **kw)

    def na():
        return out("NOT_APPLICABLE", status="N/A")

    if rule == "T1.1":
        if not ctx.require_links and not c.citations:
            return na()
        if not c.citations or {b.evidence for b in c.bindings.values()} - {
            r.evidence for r in c.citations
        }:
            return out("MISSING_CITATION", fail=True)
        return out()
    if rule == "T4.1":
        binding = c.bindings.get(key)
        if not binding:
            return out("MISSING_LINEAGE")
        e = ctx.evidence.get(binding.evidence)
        if not e or binding.field not in e.facts:
            return out("SOURCE_FIELD_UNKNOWN")
        if not binding.used_version or not e.version:
            return out("MISSING_INPUT_VERSION")
        if ctx.versions and not e.document:
            return out("DOCUMENT_UNKNOWN")
        if e.document in ctx.versions and ctx.versions[e.document] != e.version:
            return out("WRONG_VERSION", fail=True, root=["T3.1:" + binding.evidence])
        if binding.used_version != e.version:
            return out("WRONG_INPUT_VERSION", fail=True)
        return out()
    if rule.startswith("T1."):
        if rule == "T1.2" and not ctx.check_http:
            return na()
        if not c.citations:
            return out("MISSING_CITATION") if ctx.require_links else na()
        ref = c.citations[int(key)]
        e = ctx.evidence.get(ref.evidence)
        if not e:
            return out("UNKNOWN_EVIDENCE")
        if rule == "T1.2":
            return (
                out()
                if e.url and e.http_status and 200 <= e.http_status < 300
                else out("ACCESS_UNCONFIRMED")
            )
        if rule == "T1.3":
            if not ref.document or not e.document:
                return out("DOCUMENT_UNKNOWN")
            return (
                out()
                if ref.document == e.document
                else out("WRONG_DOCUMENT", fail=True)
            )
        if not ref.quote or not ref.quote.strip() or not e.text or ref.offset is None:
            return out("LOCATOR_MISSING")
        if e.text.startswith(ref.quote, ref.offset):
            return out()
        if ref.quote in e.text:
            return out("WRONG_OFFSET", fail=True)
        return out("QUOTE_NOT_LOCATED")
    if rule == "T5.1" and not ctx.cutoff:
        return na()
    if rule == "T5.2" and ctx.allowed_sources is None:
        return na()
    e = ctx.evidence.get(key)
    if key not in sources(ctx) or not e:
        return out("SOURCE_MISSING")
    if rule == "T5.1":
        if (
            not e.published
            or e.published.utcoffset() is None
            or ctx.cutoff.utcoffset() is None
        ):
            return out("AWARE_TIMESTAMPS_REQUIRED")
        return (
            out()
            if e.published <= ctx.cutoff
            else out("AFTER_CUTOFF", "Supply an earlier public source", fail=True)
        )
    if rule == "T5.2":
        if not e.kind:
            return out("SOURCE_TYPE_UNKNOWN")
        return (
            out()
            if e.kind in ctx.allowed_sources
            else out("SOURCE_NOT_ALLOWED", fail=True)
        )
    if not e.document or not e.version:
        return out("VERSION_UNKNOWN")
    if rule == "T3.1":
        desired = ctx.versions.get(e.document)
        if not desired:
            return out("REQUESTED_VERSION_UNKNOWN")
        return out() if desired == e.version else out("WRONG_VERSION", fail=True)
    related = [
        ctx.evidence[i]
        for i in sources(ctx)
        if i in ctx.evidence and ctx.evidence[i].document == e.document
    ]
    if e.supersedes:
        prior = next((p for p in related if p.version == e.supersedes), None)
        if e.supersedes == e.version:
            return out("SELF_REVISION", fail=True)
        if prior:
            if any(
                not p.published or p.published.utcoffset() is None for p in (prior, e)
            ):
                return out("REVISION_DATE_UNKNOWN")
            if prior.published > e.published:
                return out("REVISION_ORDER", fail=True)
    if (
        not ctx.allow_mixed_versions
        and len({p.version for p in related if p.version}) > 1
    ):
        return out("MIXED_VERSIONS", fail=True, root=["mixed:" + e.document])
    return out()
