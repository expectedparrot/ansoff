from __future__ import annotations

from .models import Claim, StrategicOption


def readiness(options: dict[str, StrategicOption], claims: dict[str, Claim], minimum: int = 3) -> dict:
    active = [option for option in options.values() if option.status == "active"]
    issues: list[dict] = []
    if len(active) < minimum:
        issues.append({"code": "too_few_options", "message": f"Compare at least {minimum} active options; found {len(active)}."})
    fields = {
        "supporting_claims": "supporting claims",
        "challenging_claims": "challenging claims",
        "assumption_claims": "assumption claims",
        "predictions": "testable predictions",
    }
    for option in active:
        for field, label in fields.items():
            if not getattr(option, field):
                issues.append({"code": f"missing_{field}", "option": option.id, "message": f"{option.id} needs {label}."})
        for field in ("supporting_claims", "challenging_claims", "assumption_claims"):
            missing = [claim for claim in getattr(option, field) if claim not in claims or claims[claim].retired]
            if missing:
                issues.append({"code": "invalid_claim_reference", "option": option.id, "field": field, "claims": missing,
                               "message": f"{option.id} has missing or retired claim references."})
    return {"ready": not issues, "active_options": len(active), "minimum_options": minimum, "issues": issues}


def kahn_payload(options: dict[str, StrategicOption]) -> dict:
    active = [option for option in options.values() if option.status == "active"]
    return {
        "schema": "ansoff.kahn-options.v1",
        "options": [
            {
                "ansoff_id": option.id,
                "name": option.name,
                "description": option.description,
                "hedging": False,
                "notes": f"Ansoff quadrant: {option.quadrant}; source option: {option.id}",
            }
            for option in active
        ],
        "next_step": "Add these options to a Kahn project after its scenarios are reviewed and locked, then evaluate each option across all four scenarios.",
    }
