"""Web app and JSON API.  uvicorn ddcopilot.app:app --reload"""

from __future__ import annotations

import time
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from . import demo_data
from .ch_client import CHClient, CompaniesHouseError, NotFound
from .config import Settings, get_settings
from .facts import collect
from .report import write_report
from .rules import evaluate
from .usage import UsageLog

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Due Diligence Copilot", version="1.0.0")


@lru_cache(maxsize=1)
def settings() -> Settings:
    return get_settings()


@lru_cache(maxsize=1)
def client() -> CHClient:
    s = settings()
    if s.demo_mode:
        return CHClient("demo", s.cache_ttl_s, transport=demo_data.transport())
    return CHClient(s.ch_api_key, s.cache_ttl_s)


@lru_cache(maxsize=1)
def usage() -> UsageLog:
    s = settings()
    return UsageLog(s.db_path, s.price_in_per_mtok, s.price_out_per_mtok)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health() -> dict:
    s = settings()
    return {"status": "ok", "demo_mode": s.demo_mode, "llm": s.llm_provider or "template"}


@app.get("/api/search")
def search(q: str = Query(..., min_length=2, max_length=100)) -> list[dict]:
    try:
        items = client().search(q)
    except CompaniesHouseError as e:
        raise HTTPException(502, str(e)) from e
    return [{"number": i.get("company_number"), "name": i.get("title"), "status": i.get("company_status"),
             "incorporated": i.get("date_of_creation")} for i in items]


@app.get("/api/report/{number}")
def report(number: str) -> dict:
    if not number.isalnum() or len(number) > 10:
        raise HTTPException(400, "Company numbers are up to 10 letters and digits")
    s, c, log = settings(), client(), usage()
    started, requests_before = time.perf_counter(), c.requests_made
    try:
        facts = collect(c, number)
    except NotFound as e:
        raise HTTPException(404, f"No company {number.upper()} on the register") from e
    except CompaniesHouseError as e:
        raise HTTPException(502, str(e)) from e

    if s.demo_mode:
        facts.warnings.append("Fictional demo company: source links show where the real register pages would be")
    flags = evaluate(facts)
    llm_allowed = log.llm_reports_today() < s.daily_llm_cap
    rep = write_report(facts, flags, s.llm_provider, s.llm_model, llm_allowed)
    if s.llm_provider and not llm_allowed:
        facts.warnings.append("Daily AI summary limit reached; this report uses the template writer")
    latency_ms = round((time.perf_counter() - started) * 1000)
    cost = log.record(facts.number, rep.rating, rep.usage.provider, rep.usage.model, rep.usage.input_tokens,
                      rep.usage.output_tokens, latency_ms, c.requests_made - requests_before)
    return {
        "company": {"number": facts.number, "name": facts.name, "status": facts.status, "type": facts.company_type,
                    "incorporated": facts.incorporated, "sic_codes": facts.sic_codes,
                    "active_officers": facts.active_officers},
        "rating": rep.rating,
        "flags": [asdict(f) for f in flags],
        "financials": [asdict(x) for x in facts.financials],
        "narrative": rep.narrative,
        "sources": [asdict(x) for x in facts.sources],
        "warnings": facts.warnings,
        "checks": {"unknown_citations": rep.unknown_citations, "appended_flags": rep.appended_flags},
        "meta": {"writer": rep.usage.provider, "model": rep.usage.model, "latency_ms": latency_ms,
                 "cost_usd": cost, "demo_mode": s.demo_mode},
    }


@app.get("/api/stats")
def stats() -> dict:
    return usage().stats()
