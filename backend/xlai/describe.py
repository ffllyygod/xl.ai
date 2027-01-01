"""Describe tables for the model: names, types, blanks and small category lists. Never whole rows."""
import json
import re

ROOM = 40_000  # Characters for full descriptions, about 10,000 tokens.


def column(name, kind, values, rows):
    """`values` are the cells that are not blank, as text."""
    described = {"name": name, "type": kind, "blank": rows - len(values)}
    distinct = set(values)
    if kind == "VARCHAR" and 0 < len(distinct) <= 12 and max(map(len, distinct)) <= 60:
        described["values"] = sorted(distinct)
    elif kind in ("DATE", "TIMESTAMP") and values:
        described["range"] = [min(values), max(values)]
    return described


def sampled(table):
    """A table that is too large to look at completely. Says what is certain and what only comes from a sample."""
    columns = []
    for i, (name, kind) in enumerate(zip(table.headers, table.types)):
        values = {row[i] for row in table.rows if row[i]}
        described = {"name": name, "type": kind}
        if name in table.remote["ranges"]:
            described["range"] = table.remote["ranges"][name]
        elif kind in ("DATE", "TIMESTAMP") and values:
            described["range_in_sample"] = [min(values), max(values)]
        elif kind == "VARCHAR" and values and max(map(len, values)) <= 60:
            described["some_values"] = sorted(values)[:12]
        columns.append(described)
    return {"table": table.name, "rows": table.remote["rows"], "note": "A large table. some_values and range_in_sample come from a sample, "
            "so other values exist. Name only the columns you need, never *, and filter by date where the question allows it.", "columns": columns}


def _words(text):
    # Compared by their beginning, so that "suppliers" finds "supplier".
    return {word[:5] for word in re.findall(r"[^\W_]{3,}", text.casefold())}


def fit(schema, question, room=ROOM):
    """Shorten the description of a large workspace. Tables that share words with the question keep theirs."""
    size = [len(json.dumps(table, ensure_ascii=False)) for table in schema]
    if sum(size) <= room:
        return schema
    asked = _words(question)
    match = [len(asked & _words(json.dumps(table, ensure_ascii=False))) for table in schema]
    shown, names = {}, room
    for i in sorted(range(len(schema)), key=lambda i: (-match[i], i)):
        table = schema[i]
        if size[i] <= room:
            shown[i], room = table, room - size[i]
            continue
        columns = [c["name"] for c in table["columns"]]
        length = len(json.dumps(columns, ensure_ascii=False))
        shown[i] = {"table": table["table"], "rows": table["rows"]}
        if length <= names:
            shown[i]["columns"], names = columns, names - length
    return [shown[i] for i in sorted(shown)]
