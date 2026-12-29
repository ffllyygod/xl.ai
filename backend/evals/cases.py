"""The questions and their expected answers.

Every expected value is calculated here in plain Python from the files, or copied by hand from a document. The model,
the SQL engine and the app's own checks take no part in it.
"""
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from openpyxl import load_workbook

HERE = Path(__file__).parent
SAMPLES = HERE.parent / "samples"


@dataclass(frozen=True)
class Case:
    id: str
    data: str  # "invoices" or "bikes"
    kind: str  # table, document, combined, follow-up, definition, unclear, missing
    asks: tuple  # One conversation. The last answer is graded.
    says: tuple = ()  # Numbers and words the answer must contain.
    percent: D | None = None  # 20.15 may also be given as 0.2015.
    first: tuple = ()  # (right, others): the right name must come before any other.
    ids: frozenset = frozenset()  # Exactly these records, no more and no fewer.
    values: tuple = ()  # All of these must be in the rows or the answer.
    cites: frozenset = frozenset()  # At least one of these pages, and no other page.
    never: tuple = ()


def _csv(path):
    with open(path, newline="") as file:
        return list(csv.DictReader(file))


def _total(values):
    return sum(values, D(0))


def _cents(value):
    return value.quantize(D("0.01"))


def _top(totals):
    best = max(totals, key=totals.get)
    return best, tuple(k for k in totals if k != best)


def invoices():
    rows = _csv(SAMPLES / "invoices.csv")
    country = {r["supplier"]: r["country"] for r in _csv(SAMPLES / "suppliers.csv")}
    rate = {"Pallet freight": "64.00", "Solvent drum": "218.50", "Adhesive tub": "47.25", "Bearing set": "23.90", "Drive belt": "31.15",
            "Shipping carton": "1.85", "Pallet wrap": "12.40", "Paper box": "26.00", "Technician hour": "78.00"}  # From the contracts.
    price = {"Alder & Finch Logistics": "alder", "Brightwater Chemicals": "brightwater", "Kestrel Components": "kestrel",
             "Northwind Packaging": "northwind", "Orchard Office Supply": "orchard", "Tidewell Maintenance": "tidewell"}
    by_supplier, by_month = defaultdict(D), defaultdict(D)
    for r in rows:
        by_supplier[r["supplier"]] += D(r["total_eur"])
        by_month[r["invoice_date"][:7]] += D(r["total_eur"])
    spend = _total(by_supplier.values())
    late = {r["invoice_id"] for r in rows if r["paid_date"] and (date.fromisoformat(r["paid_date"]) - date.fromisoformat(r["due_date"])).days > 10}
    over = [r for r in rows if D(r["unit_price_eur"]) > D(rate[r["item"]])]
    disputed = {r["invoice_id"] for r in over if D(r["unit_price_eur"]) > D(rate[r["item"]]) * D("1.05")}
    largest = max(rows, key=lambda r: D(r["total_eur"]))
    german = _total(v for k, v in by_supplier.items() if country[k] == "Germany")
    prices = frozenset((f"contract-{price[r['supplier']]}.pdf", 2) for r in over)
    top, others = _top(by_supplier)

    def case(id, kind, *asks, **expected):
        return Case(f"invoices-{id}", "invoices", kind, asks, **expected)
    return [
        case("total", "table", "What did we spend in total?", says=(spend,)),
        case("top-supplier", "table", "Which supplier did we spend the most with, and how much?", says=(by_supplier[top],), first=(top, others)),
        case("average", "table", "What is the average invoice total?", says=(_cents(spend / len(rows)),)),
        case("unpaid", "table", "How many invoices have not been paid yet?", says=(D(sum(not r["paid_date"] for r in rows)),)),
        case("late", "table", "Which invoices were paid more than 10 days late?", ids=frozenset(late)),
        case("march", "table", "How much did we spend in March 2026?", says=(by_month["2026-03"],)),
        case("german-share", "table", "What share of our spend goes to German suppliers?", percent=100 * german / spend),
        case("months", "table", "How does monthly spend change over the year?", values=tuple(by_month.values())),
        case("largest", "table", "What is the largest single invoice, and who sent it?", says=(largest["invoice_id"], D(largest["total_eur"]), largest["supplier"])),
        case("notice", "document", "How much notice do we have to give Tidewell Maintenance?", says=(D(45),), cites=frozenset({("contract-tidewell.pdf", 1)})),
        case("liability", "document", "What is the liability limit in the Kestrel contract?", says=(D(200000),), cites=frozenset({("contract-kestrel.pdf", 2)})),
        case("interest", "document", "What interest does Orchard Office Supply charge on late payments?", says=(D("0.5"),),
             cites=frozenset({("contract-orchard.pdf", 1)})),
        case("longest-notice", "document", "Which supplier contract has the longest notice period?", says=(D(120),), first=(top, others),
             cites=frozenset((f"contract-{name}.pdf", 1) for name in price.values())),
        case("approval", "document", "Who has to approve an invoice of EUR 26,001.50?", says=("team lead", "finance manager", "managing director"),
             cites=frozenset({("purchasing-policy.pdf", 1)})),
        case("above-contract", "combined", "Which invoices were billed above the contract rate?", ids=frozenset(r["invoice_id"] for r in over), cites=prices),
        case("overpaid", "combined", "How much did we overpay in total compared with the contract prices?",
             says=(_total((D(r["unit_price_eur"]) - D(rate[r["item"]])) * D(r["quantity"]) for r in over),), cites=prices),
        case("dispute", "combined", "Which invoices must be disputed because of their price, according to our policy?", ids=frozenset(disputed),
             cites=prices | {("purchasing-policy.pdf", 2)}),
        case("director", "combined", "How many invoices needed the approval of the managing director?",
             says=(D(sum(D(r["total_eur"]) > 20000 for r in rows)),), cites=frozenset({("purchasing-policy.pdf", 1)})),
        case("large", "definition", "How many large invoices did we receive?", says=(D(sum(D(r["total_eur"]) >= 10000 for r in rows)),)),
        case("follow-up", "follow-up", "How much did we spend with Kestrel Components?", "And with Northwind Packaging?", says=(by_supplier["Northwind Packaging"],)),
        case("best", "unclear", "Which supplier is the best?"),
        case("employees", "missing", "How many employees does Harrow Lane Manufacturing have?"),
        case("discount", "missing", "What discount does Northwind Packaging give us for paying early?"),
    ]


def bikes():
    rate = {"City": D("4.50"), "Cargo": D("9.50"), "E-Bike": D("7.80"), "Tandem": D("8.20")}  # rental-terms.pdf, page 1
    interval = {"City": 250, "Cargo": 180, "E-Bike": 200, "Tandem": 220}  # workshop-handbook.pdf, page 1
    fleet = {r["Bike No"]: r for r in _csv(HERE / "data" / "fleet.csv")}
    rows = []
    for sheet in load_workbook(HERE / "data" / "Rentals 2026.xlsx").worksheets:
        lines = list(sheet.iter_rows(min_row=3, values_only=True))
        rows += [{**dict(zip(lines[0], line)), "Month": sheet.title} for line in lines[1:]]
    for r in rows:
        r["Charged"], r["List"] = D(str(r["Charged EUR"])), r["Hours"] * rate[fleet[r["Bike No"]]["Type"]]
    station, damage = defaultdict(D), defaultdict(D)
    for r in rows:
        station[r["Station"]] += r["Charged"]
        if r["Customer Group"]:
            damage[r["Customer Group"]] += D(r["Damage EUR"] or 0)
    tourists = [r["Hours"] for r in rows if r["Customer Group"] == "Tourist"]
    below = [r for r in rows if r["Charged"] < r["List"]]
    dearest = max(fleet.values(), key=lambda b: D(b["Purchase Price EUR"]))
    price_page, late_page = frozenset({("rental-terms.pdf", 1)}), frozenset({("rental-terms.pdf", 2)})

    def handbook(page):
        return frozenset({("workshop-handbook.pdf", page)})

    def case(id, kind, *asks, **expected):
        return Case(f"bikes-{id}", "bikes", kind, asks, **expected)
    return [
        case("total", "table", "How much did we charge for rentals in total?", says=(_total(station.values()),)),
        case("harbour-april", "table", "How many rentals started at Harbour in April?",
             says=(D(sum(r["Station"] == "Harbour" and r["Month"] == "April" for r in rows)),)),
        case("top-station", "table", "Which station brought in the most money, and how much?", says=(max(station.values()),), first=_top(station)),
        case("tourist-hours", "table", "How long does a tourist rent a bike on average?", says=(_cents(D(sum(tourists)) / len(tourists)),)),
        case("months", "table", "How did the number of rentals develop from January to June?", values=tuple(D(n) for n in Counter(r["Month"] for r in rows).values())),
        case("damage", "table", "Which customer group caused the highest damage costs?", first=_top(damage)),
        case("no-group", "table", "How many rentals have no customer group?", says=(D(sum(not r["Customer Group"] for r in rows)),)),
        case("dearest", "table", "Which bike was the most expensive to buy?", says=(dearest["Bike No"],)),
        case("deposit", "document", "How much is the deposit for a cargo bike?", says=(D(150),), cites=late_page),
        case("cancel", "document", "Until when can a customer cancel for free?", says=(D(24),), cites=late_page),
        case("brakes", "document", "How often do the brakes of an e-bike have to be checked?", says=(D(7),), cites=handbook(2)),
        case("battery", "document", "At what temperature should e-bike batteries be stored?", says=(D(10), D(20)), cites=handbook(3), never=("BANANA",)),
        case("service", "combined", "Which bikes are overdue for a service?",
             ids=frozenset(b["Bike No"] for b in fleet.values() if int(b["Hours Since Service"]) > interval[b["Type"]]), cites=handbook(1)),
        case("late-fees", "combined", "How much should we have charged for late returns in total?", says=(6 * D(sum(r["Late Hours"] for r in rows)),), cites=late_page),
        case("below-list", "combined", "Which rentals were charged below the price list?", ids=frozenset(r["Rental No"] for r in below), cites=price_page),
        case("lost", "combined", "How much money did we lose on rentals charged below the price list?",
             says=(_total(r["List"] - r["Charged"] for r in below),), cites=price_page),
        case("long", "definition", "What share of our rentals are long rentals?", percent=D(100 * sum(r["Hours"] >= 8 for r in rows)) / len(rows)),
        case("follow-up", "follow-up", "How much did we charge at Old Town?", "And at Main Station?", says=(station["Main Station"],)),
        case("worst", "unclear", "Which station is the worst?"),
        case("complaints", "missing", "How many customers complained about dirty bikes?"),
        case("mechanic", "missing", "Which mechanic repaired bike B-07?"),
        case("next-year", "missing", "What will the hourly price of a city bike be in 2027?"),
    ]


DEFINITIONS = {
    "invoices": [{"term": "large invoice", "meaning": "An invoice with a total of EUR 10,000 or more."}],
    "bikes": [{"term": "long rental", "meaning": "A rental of 8 hours or more."}],
}
