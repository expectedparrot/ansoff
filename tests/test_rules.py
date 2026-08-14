from datetime import date, timedelta

import pytest

from ansoff.models import Claim, Evidence, Source
from ansoff.rules import compute_status, independence_groups


def source(id, reliability="B", internal=False):
    return Source(id=id, name=id, type="interview", reliability=reliability, internal=internal)


def evidence(id, source_id, credibility=2, type="behavioral", observed_at=None, doc=None):
    return Evidence(id=id, text=id, source=source_id, type=type, credibility=credibility, observed_at=observed_at, doc=doc)


def status(claim, ev, sources):
    return compute_status(claim, {x.id: x for x in ev}, {x.id: x for x in sources}, {})[0]


def test_assumed_and_indicated():
    assert status(Claim(id="C1", text="x", about="us"), [], []) == "assumed"
    assert status(Claim(id="C1", text="x", about="us", supports=["E1"]), [evidence("E1", "S1")], [source("S1")]) == "indicated"


def test_two_independent_b2_chains_support():
    claim = Claim(id="C1", text="x", about="us", supports=["E1", "E2"])
    assert status(claim, [evidence("E1", "S1"), evidence("E2", "S2")], [source("S1"), source("S2")]) == "supported"


def test_same_source_collapses_and_simulated_never_supports():
    claim = Claim(id="C1", text="x", about="us", supports=["E1", "E2"])
    assert status(claim, [evidence("E1", "S1"), evidence("E2", "S1")], [source("S1")]) == "indicated"
    assert status(claim, [evidence("E1", "S1"), evidence("E2", "S2")], [source("S1", "S"), source("S2", "S")]) == "assumed"


def test_internal_testimony_cap_and_contested_edge():
    claim = Claim(id="C1", text="x", about="market", supports=["E1", "E2"])
    ev = [evidence("E1", "S1", type="testimony"), evidence("E2", "S2", type="testimony")]
    assert status(claim, ev, [source("S1", internal=True), source("S2", internal=True)]) == "indicated"
    claim.contradicts = ["E3"]
    ev.append(evidence("E3", "S3", credibility=4))  # B4 = .32, exactly 25% of 1.28
    assert status(claim, ev, [source("S1", internal=True), source("S2", internal=True), source("S3")]) == "indicated"
    ev[-1].credibility = 3  # B3 = .48, below .512 threshold
    assert status(claim, ev, [source("S1", internal=True), source("S2", internal=True), source("S3")]) == "indicated"
    ev[-1].credibility = 2  # .64 == 50%, contested
    assert status(claim, ev, [source("S1", internal=True), source("S2", internal=True), source("S3")]) == "contested"


def test_stale_precedes_other_rules():
    old = date.today() - timedelta(days=366)
    claim = Claim(id="C1", text="x", about="market", supports=["E1"])
    assert status(claim, [evidence("E1", "S1", observed_at=old)], [source("S1")]) == "stale"

