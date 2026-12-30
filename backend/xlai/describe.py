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
