import json

from typer.testing import CliRunner

from ansoff.cli import app


runner = CliRunner()


def call(args, expected=0):
    result = runner.invoke(app, args)
    assert result.exit_code == expected, result.output
    return json.loads(result.stdout)


def test_recommendation_requires_compared_options(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    call(["init", "--json"])
    for index in range(1, 4):
        call(["claim", "add", "--text", f"Support {index}", "--about", "market", "--json"])
        call(["claim", "add", "--text", f"Challenge {index}", "--about", "market", "--json"])
        call(["claim", "add", "--text", f"Assumption {index}", "--about", "environment", "--json"])
    call(["option", "add", "--name", "Only option", "--description", "Premature", "--quadrant", "market_penetration", "--json"])
    assert "F7" in {finding["rule"] for finding in call(["check", "--json"])["findings"]}
    blocked = call(["option", "recommend", "O1", "--rationale", "Looks attractive", "--json"], expected=2)
    assert blocked["error"] == "recommendation_not_ready"
    assert blocked["readiness"]["ready"] is False

    for index, quadrant in enumerate(["market_penetration", "product_development", "diversification"], start=1):
        if index == 1:
            call(["option", "link", "O1", "--supports", "C1", "--challenges", "C2", "--assumptions", "C3", "--prediction", "Revenue mix rises within 24 months", "--json"])
        else:
            base = (index - 1) * 3
            call(["option", "add", "--name", f"Option {index}", "--description", "Alternative", "--quadrant", quadrant,
                  "--supports", f"C{base + 1}", "--challenges", f"C{base + 2}", "--assumptions", f"C{base + 3}",
                  "--prediction", "A measurable leading indicator moves within 12 months", "--json"])

    ready = call(["option", "readiness", "--json"])
    assert ready == {"active_options": 3, "issues": [], "minimum_options": 3, "ready": True}
    assert "F7" not in {finding["rule"] for finding in call(["check", "--json"])["findings"]}
    call(["synth", "--out", "strategy.md", "--json"])
    report = (tmp_path / "strategy.md").read_text()
    assert "## Strategic alternatives" in report
    assert "None. Alternatives have not yet produced a recommendation." in report
    recommendation = call(["option", "recommend", "O1", "--rationale", "Best evidence-adjusted option", "--json"])
    assert recommendation["option"] == "O1"
    assert recommendation["readiness"]["ready"] is True


def test_kahn_export_is_model_free(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    call(["init", "--json"])
    call(["option", "add", "--name", "Managed talent", "--description", "Own more delivery", "--quadrant", "product_development", "--json"])
    out = tmp_path / "kahn-options.json"
    result = call(["option", "export-kahn", "--out", str(out), "--json"])
    payload = json.loads(out.read_text())
    assert result["schema"] == "ansoff.kahn-options.v1"
    assert payload["options"][0]["ansoff_id"] == "O1"
    assert payload["options"][0]["name"] == "Managed talent"
