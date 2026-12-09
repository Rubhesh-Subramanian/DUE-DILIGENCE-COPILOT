"""Read iXBRL company accounts (shared with my companies-house-extractor project).

Two views of one file:
  * ground_truth(): the machine-readable tagged values (our labels)
  * visible_text(): what a person - or an LLM - reads on the page
"""

from __future__ import annotations

import re
from datetime import date

from bs4 import BeautifulSoup

# FRS 102 / FRS 105 taxonomy element names (local part, prefix varies by taxonomy year)
TAGS = {
    "company_name": ["EntityCurrentLegalOrRegisteredName"],
    "period_end": ["BalanceSheetDate", "EndDateForPeriodCoveredByReport"],
    "turnover": ["TurnoverRevenue"],
    "profit_loss": ["ProfitLoss", "ProfitLossForPeriod"],
    "net_assets": ["NetAssetsLiabilities"],
    "cash": ["CashBankOnHand", "CashBankInHand"],
    "employees": ["AverageNumberEmployeesDuringPeriod"],
}


def _local(name: str) -> str:
    return name.split(":")[-1]


def _number(el) -> float | None:
    text = el.get_text(strip=True)
    fmt = (el.get("format") or "").lower()
    if "zerodash" in fmt or "fixed-zero" in fmt or text in {"-", "–", "—"}:
        value = 0.0
    else:
        digits = re.sub(r"[^\d.]", "", text.replace(",", ""))
        if not digits:
            return None
        value = float(digits)
    value *= 10 ** int(el.get("scale", "0") or 0)
    if el.get("sign") == "-":
        value = -value
    return value


def _contexts(soup: BeautifulSoup) -> dict[str, dict]:
    """context id -> {'end': date, 'dimensional': bool}"""
    out = {}
    for ctx in soup.find_all(re.compile(r"(^|:)context$")):
        end = ctx.find(re.compile(r"(^|:)(endDate|instant)$"))
        out[ctx.get("id")] = {
            "end": date.fromisoformat(end.get_text(strip=True)) if end else None,
            "dimensional": ctx.find(re.compile(r"(^|:)segment$")) is not None,
        }
    return out


def parse(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml-xml" if html.lstrip().startswith("<?xml") else "lxml")


def ground_truth(html: str) -> dict[str, object]:
    soup = parse(html)
    contexts = _contexts(soup)
    truth: dict[str, object] = {f: None for f in TAGS}

    for el in soup.find_all(re.compile(r"(^|:)nonNumeric$")):
        name = _local(el.get("name", ""))
        if name in TAGS["company_name"] and truth["company_name"] is None:
            truth["company_name"] = " ".join(el.get_text().split())
        if name in TAGS["period_end"] and truth["period_end"] is None:
            try:
                truth["period_end"] = date.fromisoformat(el.get_text(strip=True))
            except ValueError:
                pass  # human-formatted date; fall back to contexts below

    if truth["period_end"] is None and contexts:
        ends = [c["end"] for c in contexts.values() if c["end"]]
        truth["period_end"] = max(ends) if ends else None

    # Current period, entity-level (non-dimensional) values only
    current = {cid for cid, c in contexts.items() if c["end"] == truth["period_end"] and not c["dimensional"]}
    for el in soup.find_all(re.compile(r"(^|:)nonFraction$")):
        if el.get("contextRef") not in current:
            continue
        name = _local(el.get("name", ""))
        for field, names in TAGS.items():
            if name in names and truth[field] is None:
                value = _number(el)
                truth[field] = int(value) if field == "employees" and value is not None else value
    return truth


def visible_text(html: str) -> str:
    soup = parse(html)
    for hidden in soup.find_all(re.compile(r"(^|:)(header|hidden|references|resources)$")):
        hidden.decompose()
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()
    lines = (" ".join(line.split()) for line in soup.get_text("\n").splitlines())
    return "\n".join(line for line in lines if line)
