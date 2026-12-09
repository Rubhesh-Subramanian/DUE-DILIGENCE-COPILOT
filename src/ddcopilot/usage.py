"""Per-report latency, token and cost log in SQLite, plus the daily LLM cap."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

SCHEMA = """CREATE TABLE IF NOT EXISTS reports (
    at TEXT, company TEXT, rating TEXT, provider TEXT, model TEXT,
    input_tokens INT, output_tokens INT, cost_usd REAL, latency_ms INT, ch_requests INT)"""


class UsageLog:
    def __init__(self, path: str, price_in: float, price_out: float):
        self.path, self.price_in, self.price_out = path, price_in, price_out
        with sqlite3.connect(self.path) as con:
            con.execute(SCHEMA)

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(input_tokens / 1e6 * self.price_in + output_tokens / 1e6 * self.price_out, 6)

    def record(self, company: str, rating: str, provider: str, model: str, input_tokens: int,
               output_tokens: int, latency_ms: int, ch_requests: int) -> float:
        cost = self.cost(input_tokens, output_tokens)
        with sqlite3.connect(self.path) as con:
            con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (datetime.now(UTC).isoformat(timespec="seconds"), company, rating, provider, model,
                         input_tokens, output_tokens, cost, latency_ms, ch_requests))
        return cost

    def llm_reports_today(self) -> int:
        today = datetime.now(UTC).date().isoformat()
        with sqlite3.connect(self.path) as con:
            return con.execute("SELECT count(*) FROM reports WHERE provider != 'template' AND at >= ?",
                               (today,)).fetchone()[0]

    def stats(self) -> dict:
        with sqlite3.connect(self.path) as con:
            row = con.execute("""SELECT count(*), coalesce(sum(cost_usd), 0), coalesce(avg(cost_usd), 0),
                                        coalesce(avg(latency_ms), 0), coalesce(max(latency_ms), 0)
                                 FROM reports""").fetchone()
        return {"reports": row[0], "total_cost_usd": round(row[1], 4), "avg_cost_usd": round(row[2], 5),
                "avg_latency_ms": round(row[3]), "max_latency_ms": row[4]}
