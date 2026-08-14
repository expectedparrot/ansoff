from __future__ import annotations

import io
import re
from html.parser import HTMLParser


class _Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts = []
    def handle_data(self, data):
        if data.strip(): self.parts.append(data.strip())


def extract(data: bytes, media_type: str) -> str | None:
    try:
        if "html" in media_type:
            parser = _Text(); parser.feed(data.decode("utf-8", "replace")); return re.sub(r"\s+", " ", " ".join(parser.parts))
        if media_type.startswith("text/") or media_type in {"application/json", "application/xml"}: return data.decode("utf-8", "replace")
        if "pdf" in media_type:
            from pypdf import PdfReader
            return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    except Exception:
        return None
    return None
