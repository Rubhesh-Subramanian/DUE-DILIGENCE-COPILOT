"""Turn facts and flags into a written report with verified citations.

The LLM sees only the extracted facts and the rule-based flags, never raw web content.
Its output is checked: unknown citation ids are flagged, and any high-severity flag the
model leaves out is appended, so the narrative can never hide a serious risk.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .facts import Facts
from .rules import Flag, overall_rating

SYSTEM = (
    "You are a due-diligence analyst writing a short risk summary of a UK company for a credit or "
    "procurement team. Use ONLY the facts and flags provided. Cite flags as [F1] and sources as [S1]. "
    "Do not add new risks, figures or opinions on character. Write 3 short paragraphs: overview, key risks, "
    "and what to check next. Plain British English, no headings."
)
CITE = re.compile(r"\[([FS]\d+)\]")


@dataclass
class Usage:
    provider: str = "template"
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Report:
    rating: str
    narrative: str
    usage: Usage
    unknown_citations: list[str] = field(default_factory=list)
    appended_flags: list[str] = field(default_factory=list)


def facts_payload(f: Facts, flags: list[Flag]) -> str:
    data = {
        "company": {"number": f.number, "name": f.name, "status": f.status, "type": f.company_type,
                    "incorporated": str(f.incorporated), "sic_codes": f.sic_codes,
                    "active_officers": f.active_officers},
        "financials": [{k: (str(v) if k == "period_end" else v) for k, v in asdict(x).items()} for x in f.financials],
        "flags": [{"id": x.id, "severity": x.severity, "title": x.title, "detail": x.detail,
                   "source": x.source_id} for x in flags],
        "sources": [{"id": s.id, "label": s.label} for s in f.sources],
        "data_gaps": f.warnings,
    }
    return json.dumps(data, indent=1, default=str)


COMPANY_TYPES = {"ltd": "private limited", "plc": "public limited", "llp": "limited liability partnership",
                 "private-unlimited": "private unlimited", "private-limited-guarant-nsc": "limited by guarantee"}


def money(v: float) -> str:
    return f"-£{-v:,.0f}" if v < 0 else f"£{v:,.0f}"


def template_narrative(f: Facts, flags: list[Flag]) -> str:
    """Deterministic writer, used offline, over the daily LLM cap, or if the LLM call fails."""
    age = f"incorporated on {f.incorporated}" if f.incorporated else "with no incorporation date on record"
    kind = COMPANY_TYPES.get(f.company_type, f.company_type)
    lines = [f"{f.name} ({f.number}) is a {kind} company {age}, status '{f.status}' [S1]."]
    if f.financials:
        x = f.financials[0]
        parts = [f"{label} {money(v)}" for label, v in
                 [("turnover", x.turnover), ("profit/loss", x.profit_loss), ("net assets", x.net_assets),
                  ("cash", x.cash)] if v is not None]
        if parts:
            lines.append(f"Latest accounts to {x.period_end}: " + ", ".join(parts) + f" [{x.source_id}].")
    serious = [x for x in flags if x.severity in {"high", "medium"}]
    if serious:
        lines.append("\nKey risks: " + " ".join(f"{x.title} [{x.id}]." for x in serious))
    else:
        lines.append("\nNo high or medium risk flags were raised by the register checks.")
    lines.append("\nNext steps: review the latest filed accounts in full, confirm current trading with the company, "
                 "and check any flagged items directly on the Companies House register.")
    return "\n".join(lines)


def _call_llm(provider: str, model: str, prompt: str) -> tuple[str, Usage]:
    if provider == "anthropic":
        import anthropic

        model = model or "claude-sonnet-5-5"
        msg = anthropic.Anthropic().messages.create(model=model, max_tokens=700, system=SYSTEM,
                                                    messages=[{"role": "user", "content": prompt}])
        return msg.content[0].text, Usage("anthropic", model, msg.usage.input_tokens, msg.usage.output_tokens)
    if provider == "openai":
        from openai import OpenAI

        model = model or "gpt-4o-mini"
        r = OpenAI().chat.completions.create(model=model, messages=[
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}])
        u = r.usage
        return r.choices[0].message.content or "", Usage("openai", model, u.prompt_tokens, u.completion_tokens)
    raise ValueError(f"unknown provider {provider!r}")


def verify(narrative: str, f: Facts, flags: list[Flag]) -> tuple[str, list[str], list[str]]:
    known = {x.id for x in flags} | {s.id for s in f.sources}
    cited = set(CITE.findall(narrative))
    unknown = sorted(cited - known)
    missing = [x for x in flags if x.severity == "high" and x.id not in cited]
    if missing:
        narrative += "\n\nAlso flagged: " + " ".join(f"{x.title} [{x.id}]." for x in missing)
    return narrative, unknown, [x.id for x in missing]


def write_report(f: Facts, flags: list[Flag], provider: str = "", model: str = "", llm_allowed: bool = True,
                 llm=_call_llm) -> Report:
    narrative, usage = None, Usage()
    if provider and llm_allowed:
        try:
            narrative, usage = llm(provider, model, facts_payload(f, flags))
        except Exception as e:  # noqa: BLE001 - never fail a report because the LLM is down
            f.warnings.append(f"LLM unavailable ({type(e).__name__}); used the template writer")
    if narrative is None:
        narrative = template_narrative(f, flags)
    narrative, unknown, appended = verify(narrative, f, flags)
    return Report(overall_rating(flags), narrative, usage, unknown, appended)
