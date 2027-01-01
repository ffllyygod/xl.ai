"""Check an answer against its evidence. Plain code decides here, never the model."""
import re
from decimal import Decimal

import sqlglot
from sqlglot import exp

NUMBER = re.compile(r"(?<![\w.,-])-?\d+(?:,\d{3})*(?:\.\d+)?(?![\w-]|[.,]\d)")
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
ORDINAL = re.compile(r"\b(?:top|first|leading|last|next)\s+\d+\b", re.I)
DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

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

    text = ORDINAL.sub(" ", CITATION.sub(" ", answer))
    sources = [question, sql, *(p["text"] for p in passages)]
    evidence = {n for source in sources for n in numbers(source)}
    for cell in _cells(result):
        found = numbers(cell)
        evidence.update(found)
        if not found and len(cell) > 2:
            text = text.replace(cell, " ")  # Identifiers such as INV-0053 or "Line 7B" are labels, not figures.
    if result:
        evidence.add(Decimal(len(result["rows"])))

    text = NUMBER.sub(lambda m: _signed(m, evidence), text)
    missing = [n for n in dict.fromkeys(numbers(text)) if not is_supported(n, evidence)]
    if missing:
        problems.append(f"Not found in the rows or pages: {', '.join(format(n, 'f') for n in missing)}.")
    return problems


def pages_behind(sql, passages, question):
    """Return the numbers of the passages whose values the query uses, so an answer can only cite those.

    Small whole numbers and 100 appear in any query (LIMIT 10, ROUND(x, 2), 100 * share), so they count only when the
    query states them as data.
    """
    tree = sqlglot.parse_one(sql, read="duckdb")
    stated = {id(literal) for literal in _constants(tree)}
    asked, used = set(numbers(question)), set()
    for literal in tree.find_all(exp.Literal):
        if literal.is_string or literal.find_ancestor(exp.DataType):
            continue
        value = Decimal(literal.this)
        common = value == value.to_integral_value() and (value <= 10 or value == 100)
        if value not in asked and value not in (0, 1) and (id(literal) in stated or not common):
            used.add(value)
    return [i for i, p in enumerate(passages, 1) if used & set(numbers(p["text"]))]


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
