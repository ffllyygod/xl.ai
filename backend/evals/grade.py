"""Decide whether an answer is right. Plain rules, written before the first run. No model judges here."""
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
NUMBER = re.compile(r"(?<![\w.,-])-?\d+(?:,\d{3})*(?:\.\d+)?(?![\w-]|[.,]\d)")
RECORD = re.compile(r"\b(?:INV-\d{4}|R-\d{4}|B-\d{2})\b")
NOT_THERE = re.compile(r"\b(?:not|no|none|nothing|cannot|\w+n't)\b[^.]*\b(?:data|tables?|documents?|files?|contain|mention|state|specif|list|"
                       r"include|provide|available|information|record|offer|given)", re.I)


def numbers(text):
    text = re.sub(r"\[[\d,\s]+\]", " ", RECORD.sub(" ", text))
    text = re.sub(r"\b[a-z]+\b", lambda m: WORDS.get(m[0].casefold(), m[0]), text, flags=re.I)
    return [Decimal(n.replace(",", "")) for n in NUMBER.findall(text)]


def says(expected, found):
    """Equal, or correctly rounded with at least three digits left. 371,107 passes for 371,106.78 and 371,000 does not."""
    for number in found:
        if number == expected:
            return True
        places = max(0, -number.as_tuple().exponent)
        if len(number.as_tuple().digits) >= 3 and number == round(expected, places):
            return True
    return False


def _cells(rows):
    for row in rows:
        for cell in row:
            try:
                yield Decimal(str(cell))
            except InvalidOperation:
                continue


def grade(case, reply, sources=True):
    """Return the reasons why a reply is wrong. An empty list means it is right.

    `reply` has status, text, rows and cited. `sources` is off when comparing with a model that has no citations.
    """
    text, status, wrong = reply["text"], reply["status"], []
    if case.kind == "unclear":
        return [] if status == "needs_input" else ["did not ask back"]
    if case.kind == "missing":
        return [] if status == "not_in_data" or (status == "answered" and NOT_THERE.search(text)) else ["did not say that it is missing"]
    if status != "answered":
        return [f"no answer ({status})"]
    found = numbers(text)
    for value in case.says:
        if not (value.casefold() in text.casefold() if isinstance(value, str) else says(value, found)):
            wrong.append(f"does not say {value}")
    if case.percent is not None and not (says(case.percent, found) or says(case.percent / 100, found)):
        wrong.append(f"does not say {case.percent:.2f} percent")
    if case.first:
        right, others = case.first
        place = {name: text.casefold().find(name.casefold()) for name in (right, *others)}
        if place[right] < 0 or any(0 <= place[o] < place[right] for o in others):
            wrong.append(f"does not name {right} first")
    if case.ids:
        # Rows may name other things too, such as the bike of each rental. Only records of the asked kind count.
        kinds = {record.split("-")[0] for record in case.ids}
        found_in = " ".join(str(cell) for row in reply["rows"] for cell in row) if reply["rows"] else text
        listed = {record for record in RECORD.findall(found_in) if record.split("-")[0] in kinds}
        if listed != case.ids:
            wrong.append(f"{len(case.ids - listed)} records missing, {len(listed - case.ids)} too many")
    if case.values:
        # The reader sees the rows next to the answer, so a series may be in either.
        rows, spoken = Counter(_cells(reply["rows"])), Counter(found)
        if any(rows[v] < n and spoken[v] < n for v, n in Counter(case.values).items()):
            wrong.append("the series is incomplete or different")
    for word in case.never:
        if word.casefold() in text.casefold():
            wrong.append(f"says {word}")
    if sources and case.cites:
        cited = {tuple(page) for page in reply["cited"]}
        if not cited:
            wrong.append("cites no page")
        elif cited - case.cites:
            wrong.append(f"cites a wrong page: {', '.join(f'{name} p{page}' for name, page in sorted(cited - case.cites))}")
    return wrong
