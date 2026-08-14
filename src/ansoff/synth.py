from __future__ import annotations

from collections import Counter
from datetime import date


def render(project, claims, evidence, sources, docs, worksheets, gaps, options=None, recommendations=None):
    options = options or {}
    recommendations = recommendations or {}
    statuses = Counter(c.status for c in claims.values() if not c.retired)
    cited = {cid for sheet in worksheets.values() for cid in _claim_refs(sheet)}
    cited.update(cid for option in options.values() for cid in option.supporting_claims + option.challenging_claims + option.assumption_claims)
    assumptions = [c for c in claims.values() if c.id in cited and c.status in {"assumed", "indicated"}]
    pct = round(100 * len(assumptions) / len(cited), 1) if cited else 0
    lines = ["<!-- ansoff:managed -->", f"# Strategy: {project['name']}", "", f"Generated: {date.today().isoformat()}", f"Ledger: {len(claims)} claims ({', '.join(f'{k}: {v}' for k,v in sorted(statuses.items()))}), {len(evidence)} evidence items; {pct}% of cited assertions rest on assumptions.", "", "## Situation"]
    for name, slot in worksheets.get("porter", {}).items():
        lines += ["", f"### {name.replace('_', ' ').title()}", f"Severity: {slot.get('severity', 'unset')}; trajectory: {slot.get('trajectory', 'unset')}."]
        lines += [f"{claims[c].text} [{c}]" for c in slot.get("claims", []) if c in claims]
        if slot.get("what_would_change"): lines.append(f"What would change: {slot['what_would_change']}")
        if slot.get("rationale"): lines.append(slot["rationale"])
    lines += ["", "## Capabilities", "", "| Resource | VRIO | Verdict | Claims |", "|---|---|---|---|"]
    for r in worksheets.get("vrio", {}).get("resources", []):
        flags = "/".join("yes" if r.get(k) else "no" for k in ["valuable", "rare", "inimitable", "organized"])
        lines.append(f"| {r['name']} | {flags} | {r.get('verdict', 'parity')} | {', '.join(r.get('claims', []))} |")
    lines += ["", "## Strategic alternatives"]
    for option in options.values():
        if option.status != "active": continue
        lines += ["", f"### {option.id}: {option.name}", option.description, f"Ansoff quadrant: {option.quadrant.replace('_', ' ')}.",
                  f"Supporting claims: {', '.join(option.supporting_claims) or 'none'}.", f"Challenges: {', '.join(option.challenging_claims) or 'none'}.",
                  f"Assumptions: {', '.join(option.assumption_claims) or 'none'}."]
        lines += [f"- Prediction: {prediction}" for prediction in option.predictions] or ["- Prediction: none."]
    lines += ["", "## Recommendations"]
    lines += [f"- {item.option}: {item.rationale} [{item.id}]" + (f" — override: {item.override_note}" if item.override_note else "") for item in recommendations.values()] or ["- None. Alternatives have not yet produced a recommendation."]
    lines += ["", "## Strategy kernel"]
    kernel = worksheets.get("kernel", {})
    for key in ["diagnosis", "guiding_policy"]:
        part = kernel.get(key, {}); lines += ["", f"### {key.replace('_',' ').title()}"]
        if part.get("text"): lines.append(f"{part['text']} [{', '.join(part.get('claims', []))}]")
    lines += ["", "### Actions"]
    for action in kernel.get("actions", []): lines.append(f"- {action['text']} [{', '.join(action.get('claims', []))}] (addresses: {', '.join(action.get('addresses', []))})")
    lines += ["", "## Assumptions register"]
    lines += [f"- {c.text} [{c.id}] — {c.status}" for c in assumptions] or ["- None."]
    lines += ["", "## Research agenda"]
    lines += [f"- {g['priority']:.2f}: {claims[g['claim']].text} [{g['claim']}] — {g['suggested_channel']}" for g in gaps] or ["- None."]
    lines += ["", "## Contradictions"]
    contested = [c for c in claims.values() if c.id in cited and c.status == "contested"]
    lines += [f"- {c.text} [{c.id}]" for c in contested] or ["- None."]
    lines += ["", "## Evidence appendix"]
    for c in claims.values():
        if c.id not in cited: continue
        lines += ["", f"### {c.id}: {c.text}"]
        for direction, ids in [("supports", c.supports), ("contradicts", c.contradicts)]:
            for eid in ids:
                if eid not in evidence: continue
                e = evidence[eid]; s = sources.get(e.source); grade = f"{s.reliability if s else '?'}{e.credibility}"
                doc = f", doc {e.doc[:12]}" if e.doc else ""; locator = f", {e.locator}" if e.locator else ""
                lines.append(f"- {direction}: {e.text} [{eid}, {grade}, {e.source}{doc}{locator}]")
    lines += ["", "<!-- /ansoff:managed -->", ""]
    return "\n".join(lines)


def _claim_refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "claims" and isinstance(item, list): yield from item
            else: yield from _claim_refs(item)
    elif isinstance(value, list):
        for item in value: yield from _claim_refs(item)
