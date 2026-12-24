"""Only resolve references in a caller-controlled catalog."""

from datetime import UTC, datetime
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from .models import Evidence
from .xbrl import configuration, load


class Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def resolve(ids, catalog, root, fetch=None, filings=None):
    evidence = {}
    manifest = {}
    for ref in sorted(ids):
        src = catalog.get(ref, {})
        info = {"status": "NOT_FOUND", "time": datetime.now(UTC).isoformat()}
        manifest[ref] = info
        try:
            if "filing" in src:
                f = (filings or {}).get(src["filing"])
                if not f:
                    continue
                from .xbrl import filing_evidence

                e = filing_evidence(f)
                info.update(sha256=f["sha256"], source=e.source)
            elif "fixture" in src:
                e = Evidence.model_validate(src["fixture"])
                info.update(
                    source=e.source,
                    sha256=sha256(e.model_dump_json().encode()).hexdigest(),
                )
            else:
                url = src.get("url")
                path = src.get("path")
                info.update(source=url or path)
                status = None
                if path:
                    p = (root / path).resolve()
                    if not p.is_relative_to(root.resolve()):
                        raise ValueError("Path outside source directory")
                    raw = p.read_bytes()
                elif url:
                    if not fetch or urlparse(url).scheme != "https":
                        info.update(status="INACCESSIBLE")
                        continue
                    status, raw = fetch(url)
                    info["http_status"] = status
                    if status != 200:
                        info["status"] = {403: "ACCESS_DENIED", 404: "NOT_FOUND"}.get(
                            status, "INACCESSIBLE"
                        )
                        continue
                else:
                    continue
                info["sha256"] = sha256(raw).hexdigest()
                if src.get("sha256", info["sha256"]) != info["sha256"]:
                    info.update(status="DIGEST_MISMATCH")
                    continue
                ext = Path(path or urlparse(url).path).suffix.lower()
                if ext not in (".md", ".txt", ".html", ".htm"):
                    info.update(status="UNSUPPORTED_FORMAT")
                    continue
                text = raw.decode("utf-8-sig")
                if ext in (".html", ".htm"):
                    body = Body()
                    body.feed(text)
                    text = "\n".join(body.parts)
                e = Evidence(
                    source=url or path,
                    url=url,
                    http_status=status,
                    text=text,
                    extraction="original file",
                    **src.get("metadata", {}),
                )
            if not e.text.strip():
                raise ValueError("Empty document")
            evidence[ref] = e
            info.update(status="AVAILABLE", version=e.version)
        except FileNotFoundError:
            continue
        except OSError as exc:
            info.update(status="INACCESSIBLE", detail=type(exc).__name__)
        except (ValueError, TypeError) as exc:
            info.update(status="EXTRACTION_ERROR", detail=str(exc))
    return evidence, manifest


def fetch_https(url):
    import requests

    with requests.get(url, timeout=10, allow_redirects=False, stream=True) as r:
        return r.status_code, r.content if r.status_code == 200 else b""


def read_filings(folder, registry):
    return {f["document"]: f for f in load(folder, configuration(registry))}
