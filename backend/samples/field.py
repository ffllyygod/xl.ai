"""Write the invoice data behind the examples on the home page, from the same CSV the demo uses.

Run from backend/: python samples/field.py
"""
import csv
import json
from datetime import date
from decimal import Decimal

from generate import HERE, RATES

TARGET = HERE.parents[1] / "client" / "src" / "lib" / "invoices.json"


def rows():
    with open(HERE / "invoices.csv", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            price, rate = Decimal(row["unit_price_eur"]), Decimal(RATES[row["supplier"], row["item"]])
            late = (date.fromisoformat(row["paid_date"]) - date.fromisoformat(row["due_date"])).days if row["paid_date"] else 0
            yield {"id": row["invoice_id"], "supplier": row["supplier"], "item": row["item"], "total": row["total_eur"],
                   "price": str(price), "rate": str(rate), "over": str((price - rate) * int(row["quantity"])),
                   "late": max(late, 0), "month": int(row["invoice_date"][5:7])}


if __name__ == "__main__":
    TARGET.write_text("[\n" + ",\n".join(json.dumps(row) for row in rows()) + "\n]\n", "utf-8")
