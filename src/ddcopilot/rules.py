"""Deterministic risk flags. Every flag is a plain rule over register data and cites its source.

The LLM never decides what counts as a risk; it only explains flags these rules raised.
That keeps the assessment auditable and repeatable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from .facts import Facts

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
DISTRESS_STATUSES = {"liquidation", "administration", "receivership", "insolvency-proceedings",
                     "voluntary-arrangement", "dissolved", "converted-closed", "removed"}


@dataclass
class Flag:
    id: str
    code: str
    severity: str
    title: str
    detail: str
    source_id: str
    status_based: bool = False  # excluded in back-tests: status reveals the outcome being predicted


def evaluate(f: Facts, today: date | None = None, include_status: bool = True) -> list[Flag]:
    today = today or datetime.now(UTC).date()
    raw: list[tuple[str, str, str, str, str, bool]] = []  # code, severity, title, detail, source, status_based

    def add(code, severity, title, detail, source, status_based=False):
        raw.append((code, severity, title, detail, source, status_based))

    if f.status in DISTRESS_STATUSES:
        add("status", "high", f"Company status is '{f.status}'",
            "The register shows the company is not trading normally.", "S1", True)
    if f.has_insolvency_history:
        add("insolvency_history", "high", "Insolvency history on the register",
            "Companies House records current or past insolvency proceedings.", "S1", True)
    if f.accounts_overdue:
        add("accounts_overdue", "high", "Accounts are overdue",
            "The company has not filed accounts by the statutory deadline.", "S1")
    if f.confirmation_overdue:
        add("confirmation_overdue", "medium", "Confirmation statement is overdue",
            "The annual confirmation of company details has not been filed on time.", "S1")

    fin = f.financials
    if fin and fin[0].net_assets is not None and fin[0].net_assets < 0:
        add("net_liabilities", "high", "Net liabilities",
            f"Liabilities exceed assets by £{-fin[0].net_assets:,.0f} at {fin[0].period_end}.", fin[0].source_id)
    if len(fin) >= 2 and all(x.profit_loss is not None and x.profit_loss < 0 for x in fin[:2]):
        add("consecutive_losses", "medium", "Losses in two consecutive years",
            f"Loss of £{-fin[0].profit_loss:,.0f} following £{-fin[1].profit_loss:,.0f} the year before.",
            fin[0].source_id)
    if len(fin) >= 2 and fin[0].cash is not None and fin[1].cash and fin[0].cash < 0.5 * fin[1].cash:
        add("cash_fall", "medium", "Cash more than halved",
            f"Cash fell from £{fin[1].cash:,.0f} to £{fin[0].cash:,.0f}.", fin[0].source_id)

    recent_resignations = [d for d in f.resignations if d >= today - timedelta(days=730)]
    if len(recent_resignations) >= 3:
        add("director_churn", "medium", "High officer turnover",
            f"{len(recent_resignations)} officer resignations in the last 24 months.", "S2")
    if f.active_officers == 0 and f.status == "active":
        add("no_active_officers", "high", "No active officers", "No current directors are listed.", "S2")

    recent_moves = [d for d in f.office_changes if d >= today - timedelta(days=365)]
    if len(recent_moves) >= 2:
        add("office_moves", "medium", "Registered office changed repeatedly",
            f"{len(recent_moves)} registered office changes in the last 12 months.", "S3")

    if f.incorporated and f.incorporated > today - timedelta(days=730):
        add("young_company", "low", "Limited trading history",
            f"Incorporated on {f.incorporated}, less than two years ago.", "S1")
    if f.outstanding_charges:
        src = next((s.id for s in f.sources if s.label == "Charges"), "S1")
        add("outstanding_charges", "low", f"{f.outstanding_charges} outstanding charge(s)",
            "Lenders hold security over company assets. This is common, but it ranks them ahead of "
            "unsecured creditors.", src)
    if f.last_accounts_type == "dormant":
        add("dormant", "info", "Latest accounts are dormant",
            "The company reported no significant trading in its last accounts.", "S1")
    if not fin:
        add("no_financials", "info", "No machine-readable accounts",
            "Figures could not be extracted (PDF-only or no recent accounts), so financial checks were skipped.", "S3")

    rows = [r for r in raw if include_status or not r[5]]
    rows.sort(key=lambda r: SEVERITY_ORDER[r[1]])
    return [Flag(f"F{i}", *r) for i, r in enumerate(rows, 1)]


def overall_rating(flags: list[Flag]) -> str:
    sev = [f.severity for f in flags]
    if "high" in sev:
        return "High risk"
    if sev.count("medium") >= 2:
        return "Elevated risk"
    if "medium" in sev:
        return "Some concerns"
    return "No significant flags"
