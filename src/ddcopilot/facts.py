"""Collect everything the report needs into one structure, with a numbered source for each fact."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .ch_client import CHClient, CompaniesHouseError
from .ixbrl import ground_truth

WEB = "https://find-and-update.company-information.service.gov.uk/company"


@dataclass
class Source:
    id: str
    label: str
    url: str


@dataclass
class Financials:
    period_end: date | None
    turnover: float | None
    profit_loss: float | None
    net_assets: float | None
    cash: float | None
    employees: int | None
    source_id: str


@dataclass
class Facts:
    number: str
    name: str
    status: str
    company_type: str
    incorporated: date | None
    sic_codes: list[str]
    accounts_overdue: bool
    confirmation_overdue: bool
    last_accounts_type: str | None
    last_accounts_made_up_to: date | None
    has_insolvency_history: bool
    active_officers: int
    resignations: list[date]
    appointments: list[date]
    office_changes: list[date]
    outstanding_charges: int
    financials: list[Financials] = field(default_factory=list)  # newest first
    sources: list[Source] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def source(self, label: str, url: str) -> str:
        sid = f"S{len(self.sources) + 1}"
        self.sources.append(Source(sid, label, url))
        return sid


def _d(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def collect(client: CHClient, number: str, max_accounts: int = 2) -> Facts:
    number = number.strip().upper()
    p = client.profile(number)
    officers = client.officers(number)
    filings = client.filing_history(number).get("items", [])
    charges = client.charges(number).get("items", [])

    acc = p.get("accounts") or {}
    last = acc.get("last_accounts") or {}
    facts = Facts(
        number=number,
        name=p.get("company_name", number),
        status=p.get("company_status", "unknown"),
        company_type=p.get("type", "unknown"),
        incorporated=_d(p.get("date_of_creation")),
        sic_codes=p.get("sic_codes", []),
        # accounts.overdue is deprecated in favour of accounts.next_accounts.overdue; accept either
        accounts_overdue=bool((acc.get("next_accounts") or {}).get("overdue", acc.get("overdue", False))),
        confirmation_overdue=bool((p.get("confirmation_statement") or {}).get("overdue", False)),
        last_accounts_type=last.get("type"),
        last_accounts_made_up_to=_d(last.get("made_up_to")),
        has_insolvency_history=bool(p.get("has_insolvency_history", False)),
        active_officers=int(officers.get("active_count", 0)),
        resignations=[d for o in officers.get("items", []) if (d := _d(o.get("resigned_on")))],
        appointments=[d for o in officers.get("items", []) if (d := _d(o.get("appointed_on")))],
        office_changes=[d for f in filings if f.get("type") == "AD01" and (d := _d(f.get("date")))],
        outstanding_charges=sum(1 for c in charges if c.get("status") in {"outstanding", "part-satisfied"}),
    )
    facts.source("Company profile", f"{WEB}/{number}")
    facts.source("Officers", f"{WEB}/{number}/officers")
    facts.source("Filing history", f"{WEB}/{number}/filing-history")
    if charges:
        facts.source("Charges", f"{WEB}/{number}/charges")

    accounts = [f for f in filings if f.get("category") == "accounts"
                and (f.get("links") or {}).get("document_metadata")]
    for f in accounts[:max_accounts]:
        try:
            doc = client.accounts_document(f["links"]["document_metadata"])
        except CompaniesHouseError as e:
            facts.warnings.append(f"Could not fetch accounts filed {f.get('date')}: {e}")
            continue
        if doc is None:
            facts.warnings.append(f"Accounts filed {f.get('date')} are PDF only, so figures were not extracted")
            continue
        t = ground_truth(doc)
        sid = facts.source(f"Accounts made up to {t['period_end'] or '?'} (filed {f.get('date')})",
                           f"{WEB}/{number}/filing-history/{f.get('transaction_id', '')}")
        facts.financials.append(Financials(t["period_end"], t["turnover"], t["profit_loss"], t["net_assets"],
                                           t["cash"], t["employees"], sid))
    return facts
