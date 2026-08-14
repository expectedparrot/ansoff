from __future__ import annotations

import mimetypes
from pathlib import Path

import httpx

from ansoff import __version__
from ansoff.models import DocumentMeta, TriageItem
from ansoff.store import Store
from .extract import extract


def capture(store: Store, data: bytes, *, method: str, url=None, title=None, media_type=None, tags=None, source=None, force=False):
    digest, _, existed = store.put_blob(data)
    meta_path = store.base / "objects" / digest[:2] / f"{digest}.json"
    if not meta_path.exists():
        media_type = media_type or "application/octet-stream"
        text = extract(data, media_type)
        text_hash = None
        if text:
            text_hash, _, _ = store.put_blob(text.encode())
        meta = DocumentMeta(hash=digest, url=url, title=title, fetch_method=method, media_type=media_type, byte_len=len(data), text_path=text_hash, tags=tags or [])
        store.write_json(meta_path, meta.model_dump(mode="json"))
    triage = store.load("triage")
    if digest not in triage or (force and triage[digest].status == "dismissed"):
        routed = []
        text_value = extract(data, media_type or "application/octet-stream") or ""
        for watch in store.load("watches").values():
            if watch.active and all(term.lower() in text_value.lower() for term in watch.query.split()): routed.append(watch.claim)
        triage[digest] = TriageItem(doc=digest, routed_claims=sorted(set(routed)))
        store.save("triage", triage)
    if source:
        sources = store.load("sources")
        if source not in sources: raise ValueError(f"unknown source {source}")
        if digest not in sources[source].docs: sources[source].docs.append(digest); sources[source].updated = meta.fetched_at
        store.save("sources", sources)
    return digest, existed


def fetch_url(store: Store, url: str, source=None, force=False):
    response = httpx.get(url, timeout=30, follow_redirects=True, headers={"User-Agent": f"ansoff/{__version__} (+https://github.com/expectedparrot/ansoff)"})
    response.raise_for_status()
    return capture(store, response.content, method="url", url=str(response.url), title=None, media_type=response.headers.get("content-type", "").split(";")[0], source=source, force=force)


def register_file(store: Store, path: Path, **kwargs):
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return capture(store, path.read_bytes(), method="register", media_type=media, **kwargs)
