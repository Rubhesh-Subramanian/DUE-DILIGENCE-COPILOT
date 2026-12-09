from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from ddcopilot import demo_data
from ddcopilot.ch_client import CHClient, CompaniesHouseError, NotFound
from ddcopilot.facts import collect
from ddcopilot.report import template_narrative, verify, write_report
from ddcopilot.rules import evaluate, overall_rating
from ddcopilot.usage import UsageLog


@pytest.fixture
def client():
    return CHClient("demo", transport=demo_data.transport())


@pytest.fixture
def healthy(client):
    return collect(client, "DEMO0001")


@pytest.fixture
def distressed(client):
    return collect(client, "demo0002")  # lower case is normalised


# ---------- client ----------

def test_retries_429_then_succeeds():
    calls, waits = [], []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"company_name": "X"})

    c = CHClient("k", transport=httpx.MockTransport(handler), sleep=waits.append)
    assert c.profile("123")["company_name"] == "X"
    assert len(calls) == 3 and waits == [1.0, 1.0]


def test_gives_up_after_max_retries():
    c = CHClient("k", transport=httpx.MockTransport(lambda r: httpx.Response(503)), max_retries=2,
                 sleep=lambda s: None)
    with pytest.raises(CompaniesHouseError, match="503"):
        c.profile("123")


def test_cache_avoids_repeat_requests(client):
    client.profile("DEMO0001")
    n = client.requests_made
    client.profile("DEMO0001")
    assert client.requests_made == n


def test_uses_basic_auth_with_key_as_username():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={})

    CHClient("my-key", transport=httpx.MockTransport(handler)).profile("1")
    assert seen["auth"] == httpx.BasicAuth("my-key", "")._auth_header


def test_unknown_company_raises_not_found(client):
    with pytest.raises(NotFound):
        collect(client, "DEMO9999")


# ---------- facts ----------

def test_collects_financials_from_ixbrl_newest_first(healthy):
    assert [x.turnover for x in healthy.financials] == [1_850_000, 1_620_000]
    assert healthy.financials[0].profit_loss == 142_000
    assert healthy.outstanding_charges == 1


def test_distressed_facts(distressed):
    assert distressed.accounts_overdue and distressed.confirmation_overdue
    assert distressed.financials[0].net_assets == -42_000
    assert len(distressed.office_changes) == 2 and len(distressed.resignations) == 3


# ---------- rules ----------

def test_healthy_company_has_no_serious_flags(healthy):
    flags = evaluate(healthy)
    assert {f.severity for f in flags} <= {"low", "info"}
    assert overall_rating(flags) == "No significant flags"


def test_distressed_company_flags(distressed):
    codes = {f.code for f in evaluate(distressed)}
    assert {"accounts_overdue", "confirmation_overdue", "net_liabilities", "consecutive_losses", "cash_fall",
            "director_churn", "office_moves", "outstanding_charges"} <= codes
    assert overall_rating(evaluate(distressed)) == "High risk"


def test_flags_sorted_by_severity_and_numbered(distressed):
    flags = evaluate(distressed)
    assert flags[0].severity == "high" and [f.id for f in flags][:2] == ["F1", "F2"]


def test_backtest_mode_excludes_status_flags(distressed):
    distressed.status, distressed.has_insolvency_history = "liquidation", True
    assert "status" in {f.code for f in evaluate(distressed)}
    codes = {f.code for f in evaluate(distressed, include_status=False)}
    assert not codes & {"status", "insolvency_history"}


def test_young_company_flag(healthy):
    healthy.incorporated = datetime.now(UTC).date() - timedelta(days=100)
    assert "young_company" in {f.code for f in evaluate(healthy)}


# ---------- report ----------

def test_template_report_cites_every_serious_flag(distressed):
    flags = evaluate(distressed)
    text = template_narrative(distressed, flags)
    for f in flags:
        if f.severity in {"high", "medium"}:
            assert f"[{f.id}]" in text


def test_verify_appends_omitted_high_flags_and_catches_bad_citations(distressed):
    flags = evaluate(distressed)
    text, unknown, appended = verify("All fine here [S1] [F99].", distressed, flags)
    assert unknown == ["F99"]
    assert set(appended) == {f.id for f in flags if f.severity == "high"}
    assert "Also flagged" in text


def test_llm_failure_falls_back_to_template(distressed):
    def broken(*a):
        raise TimeoutError

    rep = write_report(distressed, evaluate(distressed), "anthropic", llm=broken)
    assert rep.usage.provider == "template" and "Key risks" in rep.narrative
    assert any("LLM unavailable" in w for w in distressed.warnings)


def test_llm_output_is_used_and_verified(healthy):
    from ddcopilot.report import Usage

    def fake(provider, model, prompt):
        assert "SHERWOOD WIDGETS" in prompt
        return "Healthy company [S1].", Usage("anthropic", "m", 1000, 200)

    rep = write_report(healthy, evaluate(healthy), "anthropic", llm=fake)
    assert rep.narrative.startswith("Healthy company") and rep.usage.input_tokens == 1000


def test_cap_reached_skips_llm(healthy):
    rep = write_report(healthy, evaluate(healthy), "anthropic", llm_allowed=False,
                       llm=lambda *a: pytest.fail("LLM must not be called"))
    assert rep.usage.provider == "template"


# ---------- usage log ----------

def test_usage_cost_and_daily_count(tmp_path):
    log = UsageLog(str(tmp_path / "u.db"), price_in=3.0, price_out=15.0)
    assert log.record("X", "High risk", "anthropic", "m", 1_000_000, 100_000, 1200, 5) == 4.5
    log.record("Y", "No significant flags", "template", "", 0, 0, 300, 4)
    assert log.llm_reports_today() == 1
    assert log.stats()["reports"] == 2


# ---------- API ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("USAGE_DB", str(tmp_path / "u.db"))
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    from ddcopilot import app as app_module

    for fn in (app_module.settings, app_module.client, app_module.usage):
        fn.cache_clear()
    return TestClient(app_module.app)


def test_api_end_to_end(api):
    assert api.get("/api/health").json()["demo_mode"] is True
    found = api.get("/api/search", params={"q": "trent"}).json()
    assert found[0]["number"] == "DEMO0002"
    d = api.get("/api/report/DEMO0002").json()
    assert d["rating"] == "High risk" and d["flags"] and d["financials"]
    assert d["checks"]["unknown_citations"] == []
    assert api.get("/api/stats").json()["reports"] == 1
    assert "Due Diligence Copilot" in api.get("/").text


def test_api_errors(api):
    assert api.get("/api/report/DEMO9999").status_code == 404
    assert api.get("/api/report/bad%20input").status_code == 400
    assert api.get("/api/search", params={"q": "a"}).status_code == 422
