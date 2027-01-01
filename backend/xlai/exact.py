"""Answer simple column questions without a model. Used when the model is unavailable."""
import re
from decimal import Decimal, localcontext

from .rounding import rounded

AGGREGATE = re.compile(
    r"(?:what is (?:the )?|calculate (?:the )?|show (?:the )?)?"
    r"(sum|total|average|avg|mean|min(?:imum)?|lowest|max(?:imum)?|highest|(?:count )?missing|(?:count )?unique)"
    r"(?: of| in| for)? (.+)"
)


def _column(tables, name):
    wanted = re.sub(r"[\s_]+", " ", name.strip(' "`')).casefold()
    return [(table, i) for table in tables for i, header in enumerate(table.headers)
            if re.sub(r"[\s_]+", " ", header).casefold() == wanted]


def answer(tables, question):
    """Return {"answer", "evidence"}, or None when the question is not a plain column calculation."""
    match = AGGREGATE.fullmatch(question.strip().rstrip("?. ").casefold())
    if not match:
        return None
    op, name = match.groups()
    found = _column([t for t in tables if not t.remote], name)  # A sample would give a wrong total.
    if len(found) != 1:
        return None
    table, index = found[0]
    header, kind = table.headers[index], table.types[index]
    values = [row[index] for row in table.rows if row[index]]
    blank = len(table.rows) - len(values)
    if op.endswith("missing"):
        result = blank
    elif op.endswith("unique"):
        result = len(set(values))
    elif not values or not kind.startswith(("BIGINT", "DECIMAL")):
        return None
    else:
        with localcontext() as context:
            context.prec = 45
            numbers = [Decimal(v) for v in values]
            if op in ("sum", "total"):
                result = sum(numbers)
            elif op in ("average", "avg", "mean"):
                mean = sum(numbers) / len(numbers)
                shown = rounded(mean, max(2, int(kind[11:-1]))) if kind.startswith("DECIMAL") else mean
                result = format(shown, ".12g") if shown is mean else shown
            else:
                result = min(numbers) if op in ("min", "minimum", "lowest") else max(numbers)
    return {
        "answer": f"{op.capitalize()} of {header} is {result}.",
        "evidence": f"{table.source}, column {header}: {len(table.rows)} rows, {blank} blank, no filters.",
    }
