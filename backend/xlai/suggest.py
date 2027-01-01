"""First questions for a workspace, built from its column names. No model call needed."""
import re

MONEY = re.compile(r"total|amount|revenue|sales|cost|spend|price|value|betrag|umsatz", re.I)
CODE = re.compile(r"(^|[\s_-])(id|no|nr|number|code|zip|year|phone)$", re.I)

# Columns of daily share prices, as exchanges and common data services name them. Compared without signs and capitals.
SHARES = {
    "name": {"symbol", "ticker", "tckrsymb", "tradingsymbol", "scrip", "stock"},
    "high": {"high", "highprice", "hghpric", "dayhigh"},
    "low": {"low", "lowprice", "lwpric", "daylow"},
    "close": {"close", "closeprice", "closingprice", "clspric"},
    "volume": {"volume", "tottrdqty", "ttltradgvol", "ttltrdqnty", "totaltradedquantity", "tradedquantity"},
}


def _share_prices(table):
    """Questions about a table of share prices, or none if it does not look like one."""
    place = {}
    for i, header in enumerate(table["headers"]):
        plain = re.sub(r"[^a-z]", "", header.casefold())
        for part, names in SHARES.items():
            if plain in names:
                place.setdefault(part, i)
    if not {"name", "high", "low", "close"} <= set(place) or not any(kind in ("DATE", "TIMESTAMP") for kind in table["types"]):
        return []
    first = next((row[place["name"]] for row in table["preview"] if row[place["name"]]), None)
    return ["Which 5 stocks gained the most in percent from the first to the last day?",
            *([f"Show the closing price of {first} day by day"] if first else []),
            *(["Which 5 stocks had the highest total volume?"] if "volume" in place else []),
            "Which 5 stocks fell the most in percent on the last day?"]


def has_share_prices(table):
    return bool(_share_prices(table))


def _said(name):
    return re.sub(r"[\s_]+", " ", name).strip()


def _total(name):
    said = _said(name)
    return said if said.casefold().startswith("total") else f"total {said}"


def _amount(table):
    """The number column people most likely ask about."""
    numbers = [h for h, kind in zip(table["headers"], table["types"]) if kind.startswith(("DECIMAL", "BIGINT", "DOUBLE")) and not CODE.search(h)]
    return next((h for h in numbers if MONEY.search(h)), numbers[-1] if numbers else None)


def questions(tables, documents):
    """`tables` hold name, label, headers, types and preview. Returns at most four questions."""
    found, alike = [], {}
    for table in tables:
        if ".xlsx, " in table["label"]:
            alike.setdefault((table["label"].split(".xlsx, ")[0], *map(str.casefold, table["headers"])), []).append(table)
    for (file, *_), sheets in alike.items():
        amount = _amount(sheets[0])
        if len(sheets) > 1 and amount:
            found.append(f"How does {_said(amount)} change across the sheets of {file}.xlsx?")
            found.append(f"What is the total {_said(amount)} over all sheets?")
    for table in tables:
        found += _share_prices(table)
    for table in tables:
        columns = list(zip(table["headers"], table["types"]))
        amount = _amount(table)
        if not amount:
            found.append(f"How many rows are in {table['label']}?")
            continue
        # A column whose values repeat is worth grouping by.
        for i, (header, kind) in enumerate(columns):
            values = [row[i] for row in table["preview"] if row[i]]
            if kind == "VARCHAR" and 1 < len(set(values)) <= len(values) / 2:
                found.append(f"Which {_said(header)} has the highest {_total(amount)}?")
                break
        if any(kind in ("DATE", "TIMESTAMP") for _, kind in columns):
            found.append(f"How does {_said(amount)} change by month?")
        found.append(f"What is the average {_said(amount)}?")
    pages = [f"What are the main points of {d['name']}?" for d in documents[:2]]
    return list(dict.fromkeys([*found[:4 - len(pages)], *pages]))
