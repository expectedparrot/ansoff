import json

from typer.testing import CliRunner

from ansoff.cli import app


runner = CliRunner()


def invoke(args):
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_golden_loop_and_events(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    invoke(["init", "--name", "Demo", "--json"])
    invoke(["source", "add", "--name", "Customers", "--type", "interview", "--reliability", "B", "--json"])
    invoke(["evidence", "add", "--text", "Three customers reported delays", "--source", "S1", "--type", "testimony", "--credibility", "2", "--json"])
    claim = invoke(["claim", "add", "--text", "Delivery speed threatens retention", "--about", "customers", "--supports", "E1", "--json"])
    assert claim["claim"]["status"] == "indicated"
    invoke(["framework", "init", "porter", "--json"])
    invoke(["framework", "set", "porter", "buyer_power", "--claims", "C1", "--severity", "high", "--json"])
    invoke(["framework", "init", "kernel", "--json"])
    invoke(["framework", "set", "kernel", "diagnosis", "--text", "Delivery speed threatens retention", "--claims", "C1", "--json"])
    report = invoke(["check", "--json"])
    assert "F2" in {f["rule"] for f in report["findings"]}
    assert invoke(["gaps", "--json"])[0]["claim"] == "C1"
    invoke(["synth", "--out", "strategy.md", "--json"])
    strategy = (tmp_path / "strategy.md").read_text()
    assert "Delivery speed threatens retention [C1]" in strategy
    events = (tmp_path / ".ansoff" / "events.ndjson").read_text().splitlines()
    assert len(events) == 9


def test_survey_discrimination_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    invoke(["init", "--json"])
    invoke(["claim", "add", "--text", "Price drives switching", "--about", "customers", "--json"])
    invoke(["survey", "design", "--claims", "C1", "--audience", "customers", "--json"])
    path = tmp_path / "questions.json"
    path.write_text(json.dumps([{"qid":"q1","text":"Would you switch?","qtype":"mc","options":["yes","no"],"tests":[{"claim":"C1","direction_map":{"yes":"supports","no":"neutral"}}]}]))
    result = runner.invoke(app, ["survey", "edit", "SV1", "--json-file", str(path), "--json"])
    assert result.exit_code == 2
    assert "non-discriminating" in result.stdout
