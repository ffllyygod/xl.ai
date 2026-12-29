"""Create the synthetic demo workspace. All companies, prices and invoices are invented.

Run from backend/: python samples/generate.py
"""
import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).parent
SUPPLIERS = [
    ("Northwind Packaging", "Packaging", "Germany", 30),
    ("Alder & Finch Logistics", "Freight", "Netherlands", 45),
    ("Brightwater Chemicals", "Raw materials", "Belgium", 30),
    ("Kestrel Components", "Parts", "Poland", 60),
    ("Orchard Office Supply", "Office", "Germany", 14),
    ("Tidewell Maintenance", "Services", "Netherlands", 30),
]
# Contracted unit prices in EUR. The contracts added with document support state the same rates.
RATES = {
    ("Northwind Packaging", "Shipping carton"): "1.85",
    ("Northwind Packaging", "Pallet wrap"): "12.40",
    ("Alder & Finch Logistics", "Pallet freight"): "64.00",
    ("Brightwater Chemicals", "Solvent drum"): "218.50",
    ("Brightwater Chemicals", "Adhesive tub"): "47.25",
    ("Kestrel Components", "Bearing set"): "23.90",
    ("Kestrel Components", "Drive belt"): "31.15",
    ("Orchard Office Supply", "Paper box"): "26.00",
    ("Tidewell Maintenance", "Technician hour"): "78.00",
}
QUANTITIES = {"Shipping carton": (400, 2500), "Pallet freight": (4, 40), "Technician hour": (2, 24)}
OVERCHARGED = {9: "1.06", 23: "1.12", 41: "1.04", 58: "1.09", 77: "1.15", 96: "1.05", 118: "1.08"}


def write(name, header, rows):
    with open(HERE / name, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main():
    rng = random.Random(2026)
    terms = {name: days for name, _, _, days in SUPPLIERS}
    cent = Decimal("0.01")
    rows = []
    for number in range(1, 133):
        supplier, item = rng.choice(list(RATES))
        rate = Decimal(RATES[supplier, item])
        price = (rate * Decimal(OVERCHARGED.get(number, "1"))).quantize(cent)
        quantity = rng.randint(*QUANTITIES.get(item, (5, 120)))
        issued = date(2026, 1, 5) + timedelta(days=int(number * 2.6))
        due = issued + timedelta(days=terms[supplier])
        paid = issued + timedelta(days=rng.randint(6, terms[supplier] + 18))
        settled = paid <= date(2026, 12, 15)
        rows.append([
            f"INV-{number:04d}", supplier, item, issued, due, quantity, price, (price * quantity).quantize(cent),
            paid if settled else "", "Paid" if settled else "Open",
        ])
    write("suppliers.csv", ["supplier", "category", "country", "payment_terms_days"], SUPPLIERS)
    write("invoices.csv", ["invoice_id", "supplier", "item", "invoice_date", "due_date", "quantity",
                           "unit_price_eur", "total_eur", "paid_date", "status"], rows)


if __name__ == "__main__":
    main()
