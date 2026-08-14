from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Claim, Decision, Evidence, Recommendation, Source, StrategicOption, Survey, TriageItem, Watch

MODELS = {"sources": Source, "evidence": Evidence, "claims": Claim, "watches": Watch, "decisions": Decision, "triage": TriageItem,
          "options": StrategicOption, "recommendations": Recommendation}


class StoreError(RuntimeError):
    pass


class Store:
    def __init__(self, root: Path | str = "."):
        self.root = Path(root).resolve()
        self.base = self.root / ".ansoff"

    def require(self) -> None:
        if not (self.base / "project.json").exists():
            raise StoreError("not an Ansoff project; run `ansoff init` first")

    def init(self, name: str | None = None) -> bool:
        if (self.base / "project.json").exists():
            return False
        (self.base / "store" / "worksheets").mkdir(parents=True)
        (self.base / "store" / "surveys").mkdir(parents=True)
        (self.base / "objects").mkdir(parents=True)
        project = {"name": name or self.root.name, "created": iso(), "counters": {p: 0 for p in ["S", "E", "C", "W", "DEC", "SV", "O", "REC"]},
                   "status_rules": {"supported_total": 1.0, "supported_chain": 0.48, "indicated": 0.24, "contested_ratio": 0.4}, "edgar": {"user_agent": None}}
        self.write_json(self.base / "project.json", project)
        for name_ in MODELS:
            self.write_json(self.base / "store" / f"{name_}.json", {})
        (self.base / "events.ndjson").write_text("", encoding="utf-8")
        (self.base / ".gitignore").write_text("# Track objects by default. To exclude large blobs, uncomment:\n# objects/\n", encoding="utf-8")
        self.event("init", ["--name", project["name"]], created=["project"])
        return True

    @staticmethod
    def read_json(path: Path, default: Any = None) -> Any:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def write_json(path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(value, indent=2, sort_keys=True, default=json_default) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def project(self) -> dict:
        self.require()
        return self.read_json(self.base / "project.json")

    def next_id(self, prefix: str) -> str:
        project = self.project()
        project["counters"][prefix] = project["counters"].get(prefix, 0) + 1
        self.write_json(self.base / "project.json", project)
        return f"{prefix}{project['counters'][prefix]}"

    def load(self, kind: str) -> dict:
        self.require()
        raw = self.read_json(self.base / "store" / f"{kind}.json", {})
        model = MODELS[kind]
        return {key: model.model_validate(value) for key, value in raw.items()}

    def save(self, kind: str, values: dict) -> None:
        self.write_json(self.base / "store" / f"{kind}.json", {k: v.model_dump(mode="json") for k, v in values.items()})

    def surveys(self) -> dict[str, Survey]:
        path = self.base / "store" / "surveys"
        return {p.stem: Survey.model_validate(self.read_json(p)) for p in path.glob("SV*.json")}

    def save_survey(self, survey: Survey) -> None:
        self.write_json(self.base / "store" / "surveys" / f"{survey.id}.json", survey.model_dump(mode="json"))

    def resolve_doc(self, prefix: str) -> str:
        if len(prefix) < 8:
            raise StoreError("document prefix must be at least 8 characters")
        matches = [p.stem for p in (self.base / "objects").glob("*/*.json") if p.stem.startswith(prefix)]
        if len(matches) != 1:
            raise StoreError(f"document prefix resolved to {len(matches)} documents")
        return matches[0]

    def document(self, digest: str) -> dict:
        return self.read_json(self.base / "objects" / digest[:2] / f"{digest}.json")

    def put_blob(self, data: bytes) -> tuple[str, Path, bool]:
        digest = hashlib.sha256(data).hexdigest()
        path = self.base / "objects" / digest[:2] / f"{digest}.blob"
        existed = path.exists()
        if not existed:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return digest, path, existed

    def event(self, cmd: str, argv: list[str], *, actor: str = "cli", created: list[str] | None = None, updated: list[str] | None = None, note: str | None = None) -> None:
        event = {"ts": iso(), "cmd": cmd, "argv": argv, "actor": actor, "created": created or [], "updated": updated or [], "note": note}
        with (self.base / "events.ndjson").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True) + "\n")


def iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def json_default(value: Any):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    raise TypeError(type(value).__name__)
