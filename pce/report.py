"""Parse citation locations without fetching or interpreting sources."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .models import Reference


_SECTION = re.compile(r"^\s*(?:#{1,6}\s*)?(?:references|sources|bibliography)\s*:?\s*$", re.I)
_DEFINITION = re.compile(r"^\s*(?:[-*]\s+)?\[(?P<label>\^[\w-]+|\d+|[A-Za-z]+\d+)\]\s*:")
_ENTRY = re.compile(r"^\s*(?:[-*]\s+)?(?:\[(?P<bracket>\d+|[A-Za-z]+\d+)\]|\(?(\d+)[.)])\s*")
_LINK = re.compile(
    r"\[(?P<label>[^\]\n]+)\]\(\s*<?"
    r"(?P<url>https?://(?:[^\s<>()|]|\([^\s<>()]*\))+)>?"
    r"(?:\s+['\"][^'\"]*['\"])?\s*\)", re.I,
)
_URL = re.compile(r"https?://[^\s<>\[\]|\"']+", re.I)
_MARKER = re.compile(r"(?<!\\)\[(?P<label>\^[\w-]+|[A-Z]+\d+|\d+(?:\s*,\s*\d+)*)\]", re.I)


def _urls(line):
    links = list(_LINK.finditer(line))
    for match in links:
        yield match, match["url"], match.span("label")
    for match in _URL.finditer(line):
        if any(a.start() <= match.start() < a.end() for a in links):
            continue
        url = match[0].rstrip(".,;:!?")
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        yield match, url, None


def _blank(text):
    return "".join(ch if ch in "\r\n" else " " for ch in text)


@dataclass(frozen=True)
class Citation:
    block: int
    offset: int
    text: str
    markers: tuple[str, ...]
    source_ids: tuple[str, ...]
    role: str
    label_span: tuple[int, int] | None = None
    resolved: bool = True

    def location(self):
        return {
            "block": self.block,
            "offset": self.offset,
            "text": self.text,
            "role": self.role,
            "markers": list(self.markers),
            "source_ids": list(self.source_ids),
            "source_status": "resolved" if self.resolved else "unconfirmed",
        }


@dataclass
class ParsedReport:
    lines: list[str]
    masked: list[str]
    catalog: dict
    citations: list[Citation]

    def links(self, items):
        """Attach by span or an unambiguous trailing citation on the same line."""
        by_block = defaultdict(list)
        for item in items:
            if item.block < len(self.lines) and self.lines[item.block].startswith(item.text, item.offset):
                by_block[item.block].append(item)

        for cite in self.citations:
            if cite.role == "definition":
                continue
            group = by_block[cite.block]
            start = cite.offset
            candidates = []
            if cite.label_span:
                a, b = cite.label_span
                candidates = [
                    x for x in group if x.offset < b and a < x.offset + len(x.text)
                ]
            if not candidates:
                masked = self.masked[cite.block]
                preceding = [
                    x for x in group if x.offset < start
                    and re.search(r"\w", masked[x.offset:min(start, x.offset + len(x.text))])
                ]
                last_end = max(
                    (min(start, x.offset + len(x.text)) for x in preceding), default=0,
                )
                tail = masked[last_end:start]
                # Keep all plausible clauses in the same sentence. A URL on
                # its own line or separated by unclaimed prose stays unattributed.
                if not re.search(r"[\w;]", tail) and tail.count("|") <= 1:
                    candidates = [
                        x for x in preceding if not re.search(
                            r"[.!?][ \t]+\S",
                            masked[min(start, x.offset + len(x.text) - 1):last_end],
                        )
                    ]
            confirmed = cite.resolved and len(candidates) == 1
            yield dict(
                cite.location(),
                claim_id=candidates[0].id if confirmed else None,
                candidate_claim_ids=[x.id for x in candidates],
                status="attributed" if confirmed else "unconfirmed",
            )

    def attach(self, batch, manual_ids):
        """Keep supplied references and derive report references from the actual anchors."""
        by_claim = defaultdict(set)
        for link in self.links(batch.items):
            if link["status"] == "attributed":
                by_claim[link["claim_id"]].update(link["source_ids"])
        items = []
        for item in batch.items:
            valid = by_claim[item.id]
            refs = [
                ref for ref in item.references
                if ref.evidence in manual_ids or ref.evidence in valid
            ]
            existing = {ref.evidence for ref in refs}
            refs.extend(Reference(evidence=eid) for eid in sorted(valid - existing))
            # Preserve fields_set so extraction patches can still omit unchanged fields.
            items.append(item.model_copy(update={"references": refs}) if refs != item.references else item)
        return batch.model_copy(update={"items": items})


def parse_report(report, manual=None):
    lines = report.splitlines(keepends=True)
    masked = lines.copy()
    catalog = {eid: dict(row) for eid, row in (manual or {}).items()}
    by_url = {}
    for eid, source in catalog.items():
        if source.get("url"):
            by_url.setdefault(source["url"], eid)
    labels = defaultdict(set)
    for eid in catalog:
        labels[eid].add(eid)
    citations = []
    markers = []
    in_references = False
    next_id = 1

    for block, line in enumerate(lines):
        if _SECTION.fullmatch(line):
            in_references = True
            lines[block] = masked[block] = _blank(line)
            continue
        if re.match(r"^\s*#{1,6}\s+\S", line):
            in_references = False
        definition = _DEFINITION.match(line)
        entry = definition or (_ENTRY.match(line) if in_references else None)
        urls = sorted(_urls(line), key=lambda item: item[0].start())
        label = None
        if entry:
            label = (
                definition["label"] if definition else entry["bracket"] or entry[2]
            )
        bibliography = bool(
            (in_references and urls)
            or (definition and urls and not line[definition.end():urls[0][0].start()].strip()
                and not line[urls[-1][0].end():].strip())
        )
        if bibliography:
            lines[block] = masked[block] = _blank(line)
        else:
            chars = list(line)
            if definition:
                chars[:definition.end()] = _blank(line[:definition.end()])
            if re.fullmatch(r"[\s|:\-]+", line):
                lines[block] = _blank(line)
                chars = list(lines[block])

        for match, url, span in urls:
            if url not in by_url:
                while f"source-{next_id}" in catalog:
                    next_id += 1
                eid = f"source-{next_id}"
                next_id += 1
                by_url[url] = eid
                catalog[eid] = {"url": url}
            eid = by_url[url]
            if label:
                labels[label].add(eid)
            end = match.end() if span else match.start() + len(url)
            citation_markers = (label,) if label else ((match["label"],) if span else ())
            citations.append(Citation(
                block, match.start(), line[match.start():end], citation_markers,
                (eid,), "definition" if bibliography else "citation", span,
            ))
            if not bibliography:
                hide_from = span[1] if span else match.start()
                chars[hide_from:end] = _blank(line[hide_from:end])

        if not bibliography:
            for match in _MARKER.finditer(line, definition.end() if definition else 0):
                if any(url_match.start() <= match.start() < url_match.end()
                       for url_match, _, _ in urls):
                    continue
                tokens = tuple(label.strip() for label in match["label"].split(","))
                markers.append((block, match.start(), match[0], tokens))
                chars[match.start():match.end()] = _blank(match[0])
            masked[block] = "".join(chars)

    for block, offset, marker, tokens in markers:
        ids = set().union(*(labels[t] for t in tokens))
        citations.append(Citation(
            block, offset, marker, tokens, tuple(sorted(ids)), "citation",
            resolved=all(len(labels[t]) == 1 for t in tokens),
        ))
    citations.sort(key=lambda c: (c.block, c.offset))
    return ParsedReport(lines, masked, catalog, citations)
