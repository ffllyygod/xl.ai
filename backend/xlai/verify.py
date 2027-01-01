"""Check an answer against its evidence. Plain code decides here, never the model."""
import re
from datetime import date, timedelta
from decimal import Decimal

import sqlglot
from sqlglot import exp

from .guard import tables_in

NUMBER = re.compile(r"(?<![\w.,-])-?\d+(?:,\d{3})*(?:\.\d+)?(?![\w-]|[.,]\d)")
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
ORDINAL = re.compile(r"\b(?:top|first|leading|last|next)\s+\d+\b", re.I)
DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?!\d)")  # A time may follow without a space.

# "Fell 2.8 percent" is how people say -2.8. What counts is the last such word before the figure, in the same sentence.
FALL = r"f[ae]ll(?:s|en|ing)?|drop(?:s|ped)?|declin(?:e|es|ed)|decreas(?:e|es|ed)|lost|loss(?:es)?|losers?|losing|shrank"
RISE = (r"ris(?:e|es|en|ing)|rose|gain\w*|increas\w*|grew|grow\w*|up|higher|above|more|not|no|rall(?:y|ied|ies)|climb\w*|jump\w*|surg\w*|soar\w*"
        r"|advanc\w*|recover\w*|rebound\w*|return\w*|add(?:s|ed)?")
DIRECTION = re.compile(rf"\b(?:(?P<fall>{FALL})|{RISE})\b", re.I)
DECIMAL_TEXT = re.compile(r"-?\d+\.\d+")
SENTENCE = re.compile(r"[;\n]|[.!?]\s")
# These words also compare, as in "below 900", so they count only right next to the figure.
LOWER = "down|lower|below|less"
LOWER_BEFORE = re.compile(rf"\b(?:{LOWER})\s(?:by\s)?(?:about\s|around\s)?$", re.I)
FALL_AFTER = re.compile(rf"\s?(?:%|percent|per cent)?\s(?:{FALL}|{LOWER})\b", re.I)


WORDS = dict(zip("two three four five six seven eight nine ten".split(), range(2, 11)))
# Only what has a name and can appear in many rows. The 5 largest orders or drops may well be of the same company.
NAMED = ("stocks|shares|companies|firms|suppliers|vendors|customers|clients|products|countries|cities|states|regions|sectors|industries|stores|shops|branches"
         "|employees|people|teams|departments|categories|brands|symbols|tickers|banks|funds|stations")
SEVERAL = re.compile(rf"\b(?:which|what|top|the|show|list|name)\s+(?:me\s+)?(?:the\s+)?(?:top\s+|best\s+|first\s+)?(\d{{1,2}}|{'|'.join(WORDS)})\s+(?:\w+\s+)?(?:{NAMED})\b", re.I)
A_DATE = re.compile(r"\d{4}-\d\d(-\d\d.*)?")


MONTHS = {name: i for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[ -](?:of )?{MONTH}[ ,-]+(\d{{4}})\b", re.I)
MONTH_FIRST = re.compile(rf"\b{MONTH} (\d{{1,2}})(?:st|nd|rd|th)?,? (\d{{4}})\b", re.I)


def _mentions(question, name):
    return not name.isdigit() and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.I)


def repeated(question, result):
    """Who appears several times although the question asks for that many different ones, or None.

    "Which 3 stocks have the highest price?" over daily prices easily returns three days of the same stock.
    """
    asked = SEVERAL.search(question)
    if not asked or not 1 < len(result["rows"]) <= int(WORDS.get(asked[1].lower(), asked[1])):
        return None
    # Whole numbers may be what tells the rows apart, such as an invoice number. Dates and amounts are not.
    names = [tuple(str(v) for v in row if isinstance(v, int) or isinstance(v, str) and not A_DATE.fullmatch(v) and not DECIMAL_TEXT.fullmatch(v)) for row in result["rows"]]
    return next((", ".join(name) for name in names if name and names.count(name) > 1 and not any(_mentions(question, part) for part in name)), None)


def crossed(sql):
    """What a SELECT mixes up when it shows the lowest value next to the day of the highest one, or the other way round. None if nothing."""
    for select in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Select):
        def of(kind):
            return {found.this.sql().casefold() for shown in select.expressions for found in shown.find_all(kind) if found.find_ancestor(exp.Select) is select}

        def by(kind):
            return {found.expression.sql().casefold() for shown in select.expressions for found in shown.find_all(kind) if found.find_ancestor(exp.Select) is select}
        lowest, highest = of(exp.Min), of(exp.Max)
        for values, wrong, right, end in ((lowest - highest, by(exp.ArgMax), "arg_min", "min"), (highest - lowest, by(exp.ArgMin), "arg_max", "max")):
            if mixed := sorted(values & wrong):
                return f"Next to {end}({mixed[0]}), details of the same row come from {right}(…, {mixed[0]})."
    return None


def first_of_all(sql):
    """Where a SELECT takes the first value of everything before a day, although "before" means the last one. None if nowhere."""
    for select in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Select):
        if not select.args.get("where"):
            continue
        for found in (f for shown in select.expressions for f in shown.find_all(exp.ArgMin) if f.find_ancestor(exp.Select) is select):
            day = found.expression
            sides = {side for condition in select.args["where"].find_all(exp.LT, exp.LTE, exp.GT, exp.GTE, exp.Between, exp.EQ, exp.In) for side in _sides(condition, day)}
            if isinstance(day, exp.Column) and sides == {"to"}:
                return f"{found.sql(dialect='duckdb')} is the very first value, because only the end of the days is limited. The last value before a day is {exp.ArgMax(this=found.this, expression=day).sql(dialect='duckdb')}."
    return None


def _sides(condition, day):
    """Whether a condition limits the days at their start, their end, or both."""
    left, right = (isinstance(part, exp.Column) and part.name.casefold() == day.name.casefold() for part in (condition.this, condition.args.get("expression")))
    if left and isinstance(condition, (exp.LT, exp.LTE)) or right and isinstance(condition, (exp.GT, exp.GTE)):
        return ["to"]
    return ["from", "to"] if left and isinstance(condition, (exp.Between, exp.EQ, exp.In)) else ["from"] if left or right else []


def days(text):
    """Complete dates in free text, as year, month and day."""
    return {(int(y), int(m), int(d)) for y, m, d in DATE.findall(text)} | {(int(y), MONTHS[m[:3].lower()], int(d)) for d, m, y in DAY_FIRST.findall(text)} \
        | {(int(y), MONTHS[m[:3].lower()], int(d)) for m, d, y in MONTH_FIRST.findall(text)}


YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")  # Also where it is part of a name, such as 2026-03 or rentals_2026.


def _wrong_days(answer, sources, result, ends):
    """Dates that are in no row. Their parts may well be: with 28 April 2023 and 1 May 2024 there, 28 April 2024 is still wrong."""
    known = {day for cell in _cells(result) for day in days(cell)}
    return sorted(days(answer) - known - {day for source in sources for day in days(source)} - ends) if known else []


def _last_days(sql, result):
    """Days that a query means without writing them: the one before "day < 1 April", and the last one of a month that the rows name by its first."""
    if not sql:
        return set()
    tree, found = sqlglot.parse_one(sql, read="duckdb"), set()
    for limit in tree.find_all(exp.LT, exp.GT):
        end = limit.expression if isinstance(limit, exp.LT) else limit.this
        if not end.find(exp.Column, exp.Select):
            found |= {_later(day, -1) for literal in end.find_all(exp.Literal) for day in days(literal.this)}
    units = {unit.lower() for unit in re.findall(r"date_?trunc\(\s*'(week|month|quarter|year)'", sql, re.I)}
    for year, month, day in {day for cell in _cells(result) for day in days(cell)} if units else ():
        if "week" in units:
            found.add(_later((year, month, day), 6))
        for unit, size in (("month", 1), ("quarter", 3), ("year", 12)):
            if unit in units and day == 1 and (month - 1) % size == 0:
                end = month + size
                found.add(_later((year + (end > 12), (end - 1) % 12 + 1, 1), -1))
    return found


def _later(day, by):
    try:
        moved = date(*day) + timedelta(days=by)
    except (ValueError, OverflowError):
        return day
    return moved.year, moved.month, moved.day


def _without(text, known):
    """The text without these dates, so that their parts do not count as figures, neither here nor elsewhere in the text."""
    for pattern in (DATE, DAY_FIRST, MONTH_FIRST):
        text = pattern.sub(lambda m: " " if days(m[0]) & known else m[0], text)
    return text


def numbers(text):
    """Numbers in free text. Dates count as year, month and day."""
    text = DATE.sub(lambda m: f" {int(m[1])} {int(m[2])} {int(m[3])} ", text)
    return [Decimal(token.replace(",", "")) for token in NUMBER.findall(text)]


def is_supported(value, evidence):
    """Decide whether a number in the answer counts as backed by the evidence.

    Rule: it equals a number in the evidence, or is one of them rounded to the decimals shown.
    54.2 and 54 are fine for 54.24. "About 200,000" for 201,297.84 is not.
    """
    if value in evidence:
        return True
    step = Decimal(1).scaleb(value.as_tuple().exponent)
    return any(abs(value - known) * 2 <= step for known in evidence)


def _signed(match, evidence):
    """The figure as it is, or with a minus where the sentence says that something fell and only the negative number is known."""
    figure = match[0]
    value = Decimal(figure.replace(",", ""))
    if value <= 0 or is_supported(value, evidence) or not is_supported(-value, evidence):
        return figure
    before = SENTENCE.split(match.string[:match.start()])[-1]
    words = [*DIRECTION.finditer(before)]
    fell = words[-1]["fall"] if words else FALL_AFTER.match(match.string, match.end())
    return f"-{figure}" if fell or LOWER_BEFORE.search(before) else figure


def _cells(result):
    for row in result["rows"] if result else []:
        yield from (str(cell) for cell in row if cell is not None)


def check_answer(answer, question, result, passages, sql="", behind=()):
    """Return a list of problems. An empty list means every figure and citation was found.

    `behind` holds the passages the query took values from, if any. Then only those may be cited, and one must be.
    """
    problems = []
    cited = {int(n) for group in CITATION.findall(answer) for n in group.split(",")}
    unknown = sorted(n for n in cited if not 1 <= n <= len(passages))
    if unknown:
        problems.append(f"Citation {', '.join(f'[{n}]' for n in unknown)} does not exist.")
    elif behind and cited - set(behind):
        problems.append(f"The figures come from {', '.join(f'[{n}]' for n in behind)}. Cite only those.")
    if passages and not cited and (not result or behind):
        problems.append("The answer uses a document but cites none.")

    ends = _last_days(sql, result)
    text = ORDINAL.sub(" ", _without(CITATION.sub(" ", answer), ends))
    sources = [question, sql, *(p["text"] for p in passages)]
    evidence = {n for source in sources for n in numbers(source)}
    for cell in _cells(result):
        found = numbers(cell)
        evidence.update(found)
        if not found:
            evidence.update(map(Decimal, YEAR.findall(cell)))
        if not found and len(cell) > 2 and re.search(r"\d", cell):
            text = text.replace(cell, " ")  # Identifiers such as INV-0053 or "Line 7B" are labels, not figures.
    if result:
        evidence.add(Decimal(len(result["rows"])))
        evidence.update(Decimal(year) for name in tables_in(sql) for year in YEAR.findall(name))

    text = NUMBER.sub(lambda m: _signed(m, evidence), text)
    missing = [n for n in dict.fromkeys(numbers(text)) if not is_supported(n, evidence)]
    if missing:
        problems.append(f"Not found in the rows or pages: {', '.join(format(n, 'f') for n in missing)}.")
    if not passages and (wrong := _wrong_days(answer, sources, result, ends)):  # Documents write dates in too many ways.
        problems.append(f"No row has the date {', '.join('{}-{:02}-{:02}'.format(*day) for day in wrong)}.")
    return problems


PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b)", re.I)


def pages_behind(sql, passages, question):
    """Return the numbers of the passages whose values the query uses, so an answer can only cite those.

    Small whole numbers and 100 appear in any query (LIMIT 10, ROUND(x, 2), 100 * share), so they count only when the
    query states them as data. A limit in percent is often written as a factor, so 1.05 and 0.05 also stand for 5%, but only
    where something is multiplied by them or a ratio is compared with them. COUNT(*) > 1 has nothing to do with "1% a month".
    """
    tree = sqlglot.parse_one(sql, read="duckdb")
    stated = {id(literal) for literal in _constants(tree)}
    asked, used, shares = set(numbers(question)), set(), set()
    for literal in tree.find_all(exp.Literal):
        if literal.is_string or literal.find_ancestor(exp.DataType):
            continue
        value = Decimal(literal.this)
        common = value == value.to_integral_value() and (value <= 10 or value == 100)
        if value not in asked and value not in (0, 1) and (id(literal) in stated or not common):
            used.add(value)
        factor = value != value.to_integral_value() and value < 2
        if factor and isinstance(_around(literal), (exp.Mul, exp.Div, exp.Add, exp.Sub)) or _next_to_a_ratio(literal):
            shares |= {abs(value - 1) * 100, value * 100} if factor else {value}
    shares -= {*asked, 0, 1}
    return [i for i, p in enumerate(passages, 1)
            if used & set(numbers(p["text"])) or shares & {Decimal(n) for n in PERCENT.findall(p["text"])}]


RATIO = re.compile("pct|percent|ratio", re.I)


def _around(node):
    """What a value is part of, without brackets and casts."""
    while isinstance(node.parent, (exp.Paren, exp.Cast, exp.Neg)):
        node = node.parent
    return node.parent


def _next_to_a_ratio(literal):
    """Whether a value is compared with a percentage: a column of that name, or something that is divided."""
    limit = _around(literal)
    if not isinstance(limit, (exp.GT, exp.GTE, exp.LT, exp.LTE)):
        return False
    other = limit.expression if any(part is literal for part in limit.this.walk()) else limit.this
    return other.find(exp.Div) is not None or any(RATIO.search(column.name) for column in other.find_all(exp.Column))


def _constants(tree):
    """Numbers the query states as data: VALUES lists, SELECTs without a table, and CASE results."""
    for node in tree.walk():
        if isinstance(node, exp.Values):
            yield from node.find_all(exp.Literal)
        elif isinstance(node, exp.Select) and not (node.args.get("from") or node.args.get("from_")):
            for column in node.expressions:
                yield from column.find_all(exp.Literal)
        elif isinstance(node, exp.Case):
            for result in (*(branch.args.get("true") for branch in node.args["ifs"]), node.args.get("default")):
                if result is not None and not result.find(exp.Column):
                    yield from result.find_all(exp.Literal)


def check_copied_values(sql, passages, question):
    """Return numbers the query states as data that are in no passage and not in the question."""
    known = {n for text in (question, *(p["text"] for p in passages)) for n in numbers(text)} | {Decimal(0), Decimal(1)}
    copied = {Decimal(literal.this) for literal in _constants(sqlglot.parse_one(sql, read="duckdb"))
              if not literal.is_string and not literal.find_ancestor(exp.DataType)}
    return sorted(copied - known)
