"""Averages of amounts are shown like the amounts themselves: an average of prices in cents has cents."""
import math
from decimal import ROUND_HALF_UP, Decimal

import sqlglot
from sqlglot import exp


def average_places(sql, count, decimals):
    """Return {column index: decimals to show} for result columns that are a plain average of a decimal column.

    `count` is the number of result columns, `decimals` maps lower-case column names to the decimals in the files.
    Anything the query rounds or calculates further stays as it is.
    """
    tree = sqlglot.parse_one(sql, read="duckdb")
    named = {}
    for select in tree.find_all(exp.Select):
        for column in select.expressions:
            if isinstance(column, exp.Alias):
                named.setdefault(column.alias.casefold(), []).append(column.this)

    def places(node, seen=frozenset()):
        while isinstance(node, (exp.Alias, exp.Paren, exp.Window, exp.Filter)):
            node = node.this
        if isinstance(node, exp.Avg):
            value = node.this.unnest()
            name = value.name.casefold() if isinstance(value, exp.Column) else None
            # A name the query defines itself may be anything, such as a share.
            return max(2, decimals[name]) if name in decimals and name not in named else None
        if isinstance(node, exp.Column) and node.name.casefold() not in seen:
            name = node.name.casefold()
            found = {places(definition, seen | {name}) for definition in named.get(name, [])}
            return found.pop() if len(found) == 1 else None
        return None

    if not isinstance(tree, exp.Select) or len(tree.expressions) != count or tree.is_star:
        return {}
    found = {i: places(column) for i, column in enumerate(tree.expressions)}
    return {i: shown for i, shown in found.items() if shown is not None}


def rounded(value, places):
    # Below 1 the decimals carry the meaning: an average rate of 0.0837 is not 0.08.
    if not isinstance(value, (float, Decimal)) or not math.isfinite(value) or abs(value) < 1:
        return value
    if isinstance(value, Decimal):
        return value.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)
    # 12 digits drop the noise of floats first, so 2811.4150000000004 and 2811.4149999999995 both become 2811.42.
    # A larger average has more digits before the point and keeps all that a float holds.
    digits = max(12, len(str(int(abs(value)))) + places + 1)
    return Decimal(f"{value:.{min(digits, 17)}g}").quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def round_averages(rows, places):
    return [[rounded(value, places[i]) if i in places else value for i, value in enumerate(row)] for row in rows] if places else rows
