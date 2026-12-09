"""Back-test: do the non-status flags pick out companies that later failed?

Build a labelled CSV (company_number,failed) from the Companies House advanced search:
  * failed=1: companies now in liquidation or administration
  * failed=0: a similar number of active companies of similar age and sector

Status-based flags (liquidation status, insolvency history) are EXCLUDED, because they reveal the
answer. What remains (overdue filings, net liabilities, losses, cash falls, officer churn, office
moves) is a fair test of whether the warning signs show up in the register data.

Caveat: this uses the register as it is today, so some signals may postdate the failure itself.
For a strict test, re-run it on companies captured before they failed, using the same script.

    CH_API_KEY=... python scripts/backtest.py labelled.csv
"""

import csv
import os
import sys
from collections import Counter

from ddcopilot.ch_client import CHClient, CompaniesHouseError
from ddcopilot.facts import collect
from ddcopilot.rules import evaluate


def main(path: str) -> None:
    client = CHClient(os.environ["CH_API_KEY"])
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    tp = fp = fn = tn = 0
    hits: Counter[str] = Counter()
    for row in rows:
        try:
            facts = collect(client, row["company_number"])
        except CompaniesHouseError as e:
            print("skip", row["company_number"], e)
            continue
        flags = evaluate(facts, include_status=False)
        predicted = any(f.severity == "high" for f in flags) or sum(f.severity == "medium" for f in flags) >= 2
        actual = row["failed"].strip() == "1"
        tp += predicted and actual
        fp += predicted and not actual
        fn += actual and not predicted
        tn += not predicted and not actual
        if actual:
            hits.update(f.code for f in flags)
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    print(f"companies: {tp + fp + fn + tn}  precision: {precision:.2f}  recall: {recall:.2f}")
    print(f"confusion: TP={tp} FP={fp} FN={fn} TN={tn}")
    print("most common flags on failed companies:", hits.most_common(6))


if __name__ == "__main__":
    main(sys.argv[1])
