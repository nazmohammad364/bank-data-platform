"""Simulate our bank's core system: write one day of card transactions as a CSV.

Examples:
  python tools/generate_transactions.py 2025-03-01
  python tools/generate_transactions.py 2025-03-02 --bad-rate 0.05     # 5% broken rows
  python tools/generate_transactions.py 2025-03-03 --drift              # schema change
"""
import argparse
import csv
import os
import random
from datetime import datetime, timedelta

CATEGORIES = {"grocery": (5, 150), "fuel": (20, 90), "restaurants": (8, 120),
              "travel": (80, 1500), "electronics": (30, 2000), "pharmacy": (5, 80),
              "utilities": (40, 300), "atm_withdrawal": (20, 500)}
MERCHANTS = {"grocery": ["FreshMart", "GreenGrocer"], "fuel": ["QuickFuel", "RoadStar"],
             "restaurants": ["Bistro 9", "Taco Lane"], "travel": ["SkyJet Air", "StayWell Hotels"],
             "electronics": ["VoltHub", "PixelPoint"], "pharmacy": ["CarePlus Pharmacy"],
             "utilities": ["City Power", "AquaWorks"], "atm_withdrawal": ["ATM"]}
COLUMNS = ["transaction_id", "account_id", "transaction_ts", "amount", "currency",
           "merchant_name", "merchant_category", "channel", "status", "country"]


def make_row(day, n, rng):
    cat = rng.choice(list(CATEGORIES))
    low, high = CATEGORIES[cat]
    ts = datetime.fromisoformat(day) + timedelta(seconds=rng.randint(0, 86399))
    return {
        "transaction_id": f"T{day.replace('-', '')}{n:06d}",
        "account_id": f"A{rng.randint(1, 2000):05d}",
        "transaction_ts": ts.isoformat(sep=" "),
        "amount": f"{rng.uniform(low, high):.2f}",
        "currency": "USD",
        "merchant_name": rng.choice(MERCHANTS[cat]),
        "merchant_category": cat,
        "channel": "atm" if cat == "atm_withdrawal" else rng.choice(["online", "in_store"]),
        "status": "declined" if rng.random() < 0.04 else "approved",
        "country": "US" if rng.random() < 0.97 else rng.choice(["MX", "CA", "GB", "NG"]),
    }


def break_row(row, rng):
    """Introduce one realistic defect into a row."""
    defect = rng.choice(["null_account", "negative", "future", "bad_currency",
                         "bad_amount", "unknown_status"])
    if defect == "null_account":
        row["account_id"] = ""
    elif defect == "negative":
        row["amount"] = "-" + row["amount"]
    elif defect == "future":
        row["transaction_ts"] = "2099-01-01 00:00:00"
    elif defect == "bad_currency":
        row["currency"] = "usd "
    elif defect == "bad_amount":
        row["amount"] = row["amount"].replace(".", ",")
    else:
        row["status"] = "PENDING???"
    return row


def main():
    p = argparse.ArgumentParser()
    p.add_argument("day", help="YYYY-MM-DD")
    p.add_argument("--rows", type=int, default=3000)
    p.add_argument("--bad-rate", type=float, default=0.0)
    p.add_argument("--dup-rate", type=float, default=0.0, help="share of rows sent twice")
    p.add_argument("--drift", action="store_true", help="rename 'amount' to 'txn_amount'")
    p.add_argument("--out", default="data/landing/transactions")
    a = p.parse_args()

    rng = random.Random(a.day)              # same day -> same file, so results are repeatable
    rows = [make_row(a.day, i, rng) for i in range(a.rows)]
    rows = [break_row(r, rng) if rng.random() < a.bad_rate else r for r in rows]
    rows += [dict(r) for r in rng.sample(rows, int(len(rows) * a.dup_rate))]

    cols = list(COLUMNS)
    if a.drift:
        cols[cols.index("amount")] = "txn_amount"
        for r in rows:
            r["txn_amount"] = r.pop("amount")
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, f"transactions_{a.day}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {path}")


if __name__ == "__main__":
    main()