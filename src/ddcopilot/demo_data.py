"""Fictional companies in the exact shape of Companies House API responses.

Served through an httpx MockTransport, so demo mode and the tests run the same client,
parsing and rules code as production. Company numbers start with DEMO so they can never
be mistaken for real companies. Dates are relative to today, so the demo never goes stale.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx

DOC_HOST = "https://document-api.company-information.service.gov.uk"


def _ago(days: int) -> str:
    return (datetime.now(UTC).date() - timedelta(days=days)).isoformat()


def _ixbrl(name: str, period_end: str, turnover: int, profit: int, net_assets: int, cash: int, staff: int) -> str:
    def nf(tag: str, value: int, ctx: str) -> str:
        sign = ' sign="-"' if value < 0 else ""
        return (f'<ix:nonFraction name="core:{tag}" contextRef="{ctx}" unitRef="GBP" scale="0" '
                f'decimals="0"{sign}>{abs(value):,}</ix:nonFraction>')
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL"
 xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:core="http://xbrl.frc.org.uk/fr/2023-01-01/core"
 xmlns:bus="http://xbrl.frc.org.uk/cd/2023-01-01/business"><body>
<div style="display:none"><ix:header><ix:hidden>
<ix:nonNumeric name="bus:EntityCurrentLegalOrRegisteredName" contextRef="d">{name}</ix:nonNumeric></ix:hidden>
<ix:resources>
<xbrli:context id="d"><xbrli:entity><xbrli:identifier scheme="x">x</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:startDate>2000-01-01</xbrli:startDate><xbrli:endDate>{period_end}</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="i"><xbrli:entity><xbrli:identifier scheme="x">x</xbrli:identifier></xbrli:entity>
<xbrli:period><xbrli:instant>{period_end}</xbrli:instant></xbrli:period></xbrli:context>
</ix:resources></ix:header></div>
<h1>{name}</h1><p>Balance sheet date <ix:nonNumeric name="bus:BalanceSheetDate" contextRef="i">{period_end}</ix:nonNumeric></p>
<p>Turnover {nf("TurnoverRevenue", turnover, "d")}</p>
<p>Profit/(loss) {nf("ProfitLoss", profit, "d")}</p>
<p>Cash at bank {nf("CashBankOnHand", cash, "i")}</p>
<p>Net assets {nf("NetAssetsLiabilities", net_assets, "i")}</p>
<p>Employees <ix:nonFraction name="core:AverageNumberEmployeesDuringPeriod" contextRef="d" unitRef="pure" decimals="0">{staff}</ix:nonFraction></p>
</body></html>"""


def _company(number, name, status, created, acc_overdue, cs_overdue, insolvency, officers, filings, charges, docs):
    return {"number": number, "name": name, "profile": {
        "company_number": number, "company_name": name, "company_status": status, "type": "ltd",
        "date_of_creation": created, "sic_codes": ["62020"], "has_insolvency_history": insolvency,
        "has_charges": bool(charges),
        "accounts": {"next_accounts": {"overdue": acc_overdue}, "overdue": acc_overdue,
                     "last_accounts": {"made_up_to": _ago(400), "type": "small"}},
        "confirmation_statement": {"overdue": cs_overdue}},
        "officers": officers, "filings": filings, "charges": charges, "docs": docs}


def _officer(name, appointed, resigned=None):
    o = {"name": name, "officer_role": "director", "appointed_on": appointed}
    if resigned:
        o["resigned_on"] = resigned
    return o


def _accounts_filing(tid, filed):
    return {"category": "accounts", "type": "AA", "date": filed, "transaction_id": tid,
            "description": "accounts-with-accounts-type-small",
            "links": {"document_metadata": f"{DOC_HOST}/document/{tid}"}}


COMPANIES = {
    "DEMO0001": _company(
        "DEMO0001", "SHERWOOD WIDGETS LIMITED (DEMO)", "active", _ago(365 * 9), False, False, False,
        {"active_count": 3, "items": [_officer("PATEL, Asha", _ago(365 * 9)), _officer("JONES, Mark", _ago(365 * 6)),
                                      _officer("OKAFOR, Ngozi", _ago(365 * 3))]},
        [_accounts_filing("DEMOA1", _ago(300)), _accounts_filing("DEMOA2", _ago(665))],
        [{"status": "outstanding", "created_on": _ago(900)}],
        {"DEMOA1": _ixbrl("SHERWOOD WIDGETS LIMITED", _ago(400), 1_850_000, 142_000, 530_000, 310_000, 23),
         "DEMOA2": _ixbrl("SHERWOOD WIDGETS LIMITED", _ago(765), 1_620_000, 98_000, 388_000, 275_000, 21)}),
    "DEMO0002": _company(
        "DEMO0002", "TRENT TRADING LTD (DEMO)", "active", _ago(365 * 4), True, True, False,
        {"active_count": 1, "items": [_officer("SMITH, Dan", _ago(200)),
                                      _officer("BROWN, Lee", _ago(365 * 4), _ago(150)),
                                      _officer("GREEN, Amy", _ago(365 * 3), _ago(300)),
                                      _officer("WHITE, Sam", _ago(365 * 2), _ago(500))]},
        [{"category": "address", "type": "AD01", "date": _ago(60)},
         {"category": "address", "type": "AD01", "date": _ago(200)},
         _accounts_filing("DEMOB1", _ago(500)), _accounts_filing("DEMOB2", _ago(865))],
        [{"status": "outstanding", "created_on": _ago(400)}, {"status": "outstanding", "created_on": _ago(700)}],
        {"DEMOB1": _ixbrl("TRENT TRADING LTD", _ago(600), 410_000, -85_000, -42_000, 9_000, 6),
         "DEMOB2": _ixbrl("TRENT TRADING LTD", _ago(965), 520_000, -31_000, 43_000, 64_000, 8)}),
}


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.url.host.startswith("document-api"):
        tid = path.split("/")[2]
        doc = next((c["docs"][tid] for c in COMPANIES.values() if tid in c["docs"]), None)
        if doc is None:
            return httpx.Response(404)
        if path.endswith("/content"):
            return httpx.Response(200, text=doc, headers={"Content-Type": "application/xhtml+xml"})
        return httpx.Response(200, json={"resources": {"application/xhtml+xml": {}, "application/pdf": {}}})

    if path == "/search/companies":
        q = request.url.params.get("q", "").lower()
        items = [{"company_number": n, "title": c["name"], "company_status": c["profile"]["company_status"],
                  "date_of_creation": c["profile"]["date_of_creation"]}
                 for n, c in COMPANIES.items() if q in c["name"].lower() or q in n.lower() or q in {"demo", ""}]
        return httpx.Response(200, json={"items": items})

    parts = path.strip("/").split("/")
    c = COMPANIES.get(parts[1]) if len(parts) >= 2 and parts[0] == "company" else None
    if c is None:
        return httpx.Response(404, json={"errors": [{"error": "company-profile-not-found"}]})
    if len(parts) == 2:
        return httpx.Response(200, json=c["profile"])
    resource = parts[2]
    if resource == "officers":
        return httpx.Response(200, json=c["officers"])
    if resource == "filing-history":
        return httpx.Response(200, json={"items": c["filings"]})
    if resource == "charges":
        return httpx.Response(200, json={"items": c["charges"]}) if c["charges"] else httpx.Response(404)
    return httpx.Response(404)


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(handler)


if __name__ == "__main__":
    print(json.dumps(list(COMPANIES), indent=1))
