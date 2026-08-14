from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Iterable

from .models import Claim, DocumentMeta, Evidence, Source

R = {"A": 1.0, "B": .8, "C": .6, "D": .4, "E": .2, "F": .3, "S": 0.0}
Q = {1: 1.0, 2: .8, 3: .6, 4: .4, 5: .1, 6: .3}
HALF_LIFE = {"market": 365, "customers": 365, "competitors": 365, "environment": 730, "us": 545}


class UnionFind:
    def __init__(self, items: Iterable[str]): self.parent = {x: x for x in items}
    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]; x = self.parent[x]
        return x
    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb: self.parent[rb] = ra


def evidence_weight(e: Evidence, sources: dict[str, Source]) -> float:
    return R[sources[e.source].reliability] * Q[e.credibility]


def independence_groups(items: list[Evidence], docs: dict[str, DocumentMeta]) -> list[list[Evidence]]:
    uf = UnionFind([e.id for e in items])
    by_source: dict[str, list[Evidence]] = defaultdict(list)
    for e in items: by_source[e.source].append(e)
    for group in by_source.values():
        for e in group[1:]: uf.union(group[0].id, e.id)
    graph: dict[str, set[str]] = defaultdict(set)
    for digest, doc in docs.items():
        for other in doc.derived_from:
            graph[digest].add(other); graph[other].add(digest)
    components: dict[str, int] = {}
    for digest in graph:
        if digest in components: continue
        stack = [digest]; marker = len(components) + 1
        while stack:
            node = stack.pop()
            if node in components: continue
            components[node] = marker; stack.extend(graph[node])
    by_component: dict[int, list[Evidence]] = defaultdict(list)
    for e in items:
        if e.doc and e.doc in components: by_component[components[e.doc]].append(e)
    for group in by_component.values():
        for e in group[1:]: uf.union(group[0].id, e.id)
    result: dict[str, list[Evidence]] = defaultdict(list)
    for e in items: result[uf.find(e.id)].append(e)
    return list(result.values())


def _age_days(e: Evidence) -> int:
    point = e.observed_at or e.created.date()
    return (datetime.now(timezone.utc).date() - point).days


def compute_status(claim: Claim, evidence: dict[str, Evidence], sources: dict[str, Source], docs: dict[str, DocumentMeta], config: dict | None = None) -> tuple[str, list[str]]:
    if claim.status_override: return claim.status_override, ["L3"]
    config = config or {}
    supporting = [evidence[x] for x in claim.supports if x in evidence and not evidence[x].retired]
    opposing = [evidence[x] for x in claim.contradicts if x in evidence and not evidence[x].retired]
    support_groups = independence_groups(supporting, docs)
    oppose_groups = independence_groups(opposing, docs)
    sw = [max(evidence_weight(e, sources) for e in g) for g in support_groups]
    ow = [max(evidence_weight(e, sources) for e in g) for g in oppose_groups]
    half = claim.half_life_days or HALF_LIFE[claim.about]
    if support_groups and all(min(_age_days(e) for e in g) > half for g in support_groups): return "stale", ["R1"]
    if sum(sw) > 0 and sum(ow) > 0 and sum(ow) >= config.get("contested_ratio", .4) * sum(sw): return "contested", ["R2"]
    qualifies = len([w for w in sw if w > 0]) >= 2 and sum(sw) >= config.get("supported_total", 1.0) and max(sw, default=0) >= config.get("supported_chain", .48)
    guarded = supporting and claim.about in {"market", "customers", "competitors"} and all(e.type == "testimony" and sources[e.source].internal for e in supporting)
    if qualifies and not guarded: return "supported", ["R3"]
    if guarded and qualifies: return "indicated", ["R4"]
    if max(sw, default=0) >= config.get("indicated", .24): return "indicated", ["R5"]
    return "assumed", ["R6"]


def recompute(claims, evidence, sources, docs, config=None):
    changed = {}
    for claim in claims.values():
        old = claim.status
        claim.status = compute_status(claim, evidence, sources, docs, config)[0]
        if old != claim.status: changed[claim.id] = {"from": old, "to": claim.status}
    return changed


def finding(rule, level, message, **context): return {"rule": rule, "level": level, "message": message, "context": context}


def check(claims, evidence, sources, docs, worksheets, config=None):
    out = []
    for e in evidence.values():
        if re.search(r"\b(because|therefore|clearly|must mean|suggests that)\b", e.text, re.I): out.append(finding("L1", "warning", "Evidence text may be interpretive", evidence=e.id))
        if e.source not in sources or (e.doc and e.doc not in docs): out.append(finding("L5", "error", "Evidence has a dangling reference", evidence=e.id))
    cited = set()
    for claim in claims.values():
        missing = [x for x in claim.supports + claim.contradicts if x not in evidence]
        if missing: out.append(finding("L5", "error", "Claim has dangling evidence", claim=claim.id, missing=missing))
        status, rules = compute_status(claim, evidence, sources, docs, config)
        if not claim.supports and not claim.contradicts and claim.status != "assumed": out.append(finding("L2", "error", "Claim without evidence is not assumed", claim=claim.id))
        if claim.status_override: out.append(finding("L3", "info", "Claim status is overridden", claim=claim.id, note=claim.override_note))
        if "R4" in rules: out.append(finding("K3", "info", "Internal testimony caps an outside-view claim", claim=claim.id))
        if claim.status == "supported":
            half = claim.half_life_days or HALF_LIFE[claim.about]
            if any(_age_days(evidence[x]) >= .75 * half for x in claim.supports if x in evidence): out.append(finding("L4", "warning", "Supported claim relies on aging evidence", claim=claim.id))
    for name, sheet in worksheets.items():
        for path, slot in walk_slots(name, sheet):
            for cid in slot.get("claims", []):
                cited.add(cid)
                if cid not in claims: out.append(finding("L5", "error", "Worksheet has dangling claim", worksheet=path, claim=cid))
                elif claims[cid].status == "assumed": out.append(finding("F1", "info", "Worksheet cites an assumed claim", worksheet=path, claim=cid))
                elif claims[cid].status == "contested": out.append(finding("F6", "warning", "Worksheet cites a contested claim", worksheet=path, claim=cid))
    kernel = worksheets.get("kernel", {})
    gp = kernel.get("guiding_policy", {}).get("text", "")
    if gp and not re.search(r"\b(not|only|instead of|rather than|stop)\b", gp, re.I): out.append(finding("F5", "warning", "Guiding policy may rule nothing out"))
    porter = worksheets.get("porter", {})
    addressed = {x for a in kernel.get("actions", []) for x in a.get("addresses", [])}
    for slot, value in porter.items():
        if value.get("severity") == "high" and f"porter.{slot}" not in addressed and slot not in addressed: out.append(finding("F2", "warning", "High-severity force has no responsive action", slot=slot))
    return sorted(out, key=lambda x: (x["rule"] != "F6", x["level"] != "error", x["rule"]))


def walk_slots(name, sheet):
    if name == "vrio":
        for i, resource in enumerate(sheet.get("resources", [])): yield f"vrio.resources.{i}", resource
    elif name == "kernel":
        for key in ["diagnosis", "guiding_policy"]: yield f"kernel.{key}", sheet.get(key, {})
        for i, action in enumerate(sheet.get("actions", [])): yield f"kernel.actions.{i}", action
    else:
        for key, value in sheet.items(): yield f"{name}.{key}", value
