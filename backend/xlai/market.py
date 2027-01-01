"""What the app knows about daily share prices from Indian exchanges: how to recognise them, how to calculate with them, and what to ask."""
import re
from dataclasses import dataclass
from datetime import date
from statistics import median

import sqlglot
from sqlglot import exp

from .funds import FUNDS, NAMES, is_fund
from .guard import tables_in

# Columns as the exchanges and common data services name them. Compared without signs and capitals.
COLUMNS = {
    "name": {"symbol", "ticker", "tckrsymb", "tradingsymbol", "scrip", "stock"},
    "high": {"high", "highprice", "hghpric", "dayhigh"},
    "low": {"low", "lowprice", "lwpric", "daylow"},
    "close": {"close", "closeprice", "closingprice", "clspric"},
    "previous": {"prevclose", "previousclose", "prvsclsgpric", "prevcloseprice", "previouscloseprice"},
    "series": {"series", "sctysrs"},
    "isin": {"isin", "isinno", "isinnumber", "isincode"},
    "volume": {"volume", "tottrdqty", "ttltradgvol", "ttltrdqnty", "totaltradedquantity", "tradedquantity"},
    "value": {"turnover", "turnoverlacs", "tottrdval", "ttltrfval", "tradedvalue", "totaltradedvalue"},
    "factor": {"adjfactor", "adjustfactor", "adjustmentfactor", "adjustingfactor"},  # What a price has to be multiplied by, for later splits and bonus issues.
    "delivery": {"delivper", "deliveryper", "deliverypercent", "deliverypercentage", "deliverypct"},
}
ADJUSTED = re.compile("adj.*clo?s|clo?s.*adj")  # A second close, adjusted for splits and bonus issues.
DAYS = {"day", "date", "dt", "tradedate", "tradedt", "tradeday", "traddt", "tradingdate", "tradingday", "bizdt", "pricedate", "priceday", "pricedt", "quotedate",
        "sessiondate", "asofdate", "asof"}
STAMPS = {"timestamp", "datetime"}  # The trading day in older files of the NSE, elsewhere often the time at which a row was added.
ADDED = re.compile("creat|updat|insert|load|modif|ingest|import|added|fetch")
TERMS = {"expiry", "expirydate", "expirydt", "xprydt", "strike", "strikeprice", "strikepr", "strkpric", "optiontype", "optiontyp", "optntp"}  # Of futures and options.
STOCKS = "('EQ', 'BE', 'BZ')"  # Series of shares at the NSE. Others are bonds, funds and the like.
WELL_KNOWN = "RELIANCE"  # Most people know it, so it is the best example if the table has it.

PLAN = """Some of these tables hold daily share prices from an Indian stock exchange (NSE or BSE). Rules for questions about them:
- "SIGNALS" has one row for each share that was traded on the newest day, with the usual measures already calculated:
  change, averages, RSI, breakouts, 52-week high, rises in a row, growth. Whenever it has what a question needs, use it
  alone and do not calculate the same again. For example:
  breakout: close > high_20. Crossed above the 50-day average on the last day: days_above_avg_50 = 1. 50-day average crossed
  above the 200-day average in the last 5 days: days_avg_50_above_200 <= 5. Higher on each of the last 5 days: days_rising >= 5.
  Nearest to the 52-week high: order by below_high_52w_pct. How many rose or fell: count by moved.
- Use the table with the daily prices for one share over time, for an earlier day, or for a period that SIGNALS does not have.
- One share day by day, for at most 50 trading days and without a period the newest 50:
  SELECT DAY, CLOSE FROM PRICES WHERE SYMBOL = 'TCS'STOCKS ORDER BY DAY DESC LIMIT 50
- One share over a longer time, one row for each month:
  SELECT max(DAY) AS month_end, arg_max(CLOSE, DAY) AS close, max(HIGH) AS highest, min(LOW) AS lowest FROM LONGER
  WHERE SYMBOL = 'TCS'STOCKS GROUP BY date_trunc('month', DAY) ORDER BY month_end
- How one or a few shares did in a month, a year or between two days. Use this query as it is, with other symbols and days. BEFORE has
  the close of the day before, so the first one in the period is the close before the period:
  SELECT SYMBOL, arg_min(BEFORE, DAY) AS close_before, arg_max(CLOSE, DAY) AS last_close,
  round((arg_max(CLOSE, DAY) / arg_min(BEFORE, DAY) - 1) * 100, 2) AS change_pct, max(HIGH) AS highest, arg_max(DAY, HIGH) AS highest_on,
  min(LOW) AS lowest, arg_min(DAY, LOW) AS lowest_on FROM HISTORY WHERE SYMBOL IN ('TCS', 'INFY')STOCKS
  AND DAY BETWEEN '2026-12-01' AND '2026-12-31' GROUP BY SYMBOL
- Never ask the reader back about shares, and never refuse because a word is vague. Take the usual meaning and answer with a query:
  best, top, good, strong, performance, recommend: highest change in percent. Worst, weak: lowest. Gainers and losers: change_pct. Momentum: highest
  change_3m_pct. Volatile: highest stddev of the daily changes in percent over the last year. How one share or the market is doing: its
  row in SIGNALS with the change of the day, a month and a year, or for the market the counts by moved. Comparing shares: their rows in SIGNALS.
  With no period named, use change_1y_pct, or the longest change there is. With no number named, return 10.
- "Last year" and "last whole year" are the calendar year before that of the newest day, from 1 January to 31 December. "Over the last year" and
  "in the last 12 months" are change_1y_pct. "Last month" is the calendar month before that of the newest day, "the last 3 months" change_3m_pct.
- A name that fits several shares, such as Tata, means all of them: SYMBOL LIKE 'TATA%'.
- All shares in a month or a calendar year. The last line leaves out shares that were listed later, which have no change for the whole period.
  If all prices start later than the period, choose cannot_answer and say from when they go:
  SELECT SYMBOL, arg_min(BEFORE, DAY) AS close_before, arg_max(CLOSE, DAY) AS last_close,
  round((arg_max(CLOSE, DAY) / arg_min(BEFORE, DAY) - 1) * 100, 2) AS change_pct FROM HISTORY
  WHERE DAY BETWEEN '2026-01-01' AND '2026-12-31'STOCKSFIRMS
  GROUP BY SYMBOL HAVING min(DAY) <= '2026-01-10' ORDER BY change_pct DESC LIMIT 10
ADJUSTING- Totals of a period are made from the daily prices too:
  SELECT SYMBOL, TOTAL FROM PRICES WHERE DAY BETWEEN '2026-12-01' AND '2026-12-31'STOCKSFIRMS
  GROUP BY SYMBOL ORDER BY 2 DESC LIMIT 5
- Funds (ETFs) such as NIFTYBEES or LIQUIDBEES are not stocks. SIGNALS leaves them out. For a question about a fund use PRICES.
- "Today", "latest" and "last day" mean the newest day in the table, and "yesterday" the trading day before it. Never use
  current_date. "The last 5 days" are the 5 newest dates in the table.
- "not_possible_yet" lists measures that need more history than there is. If a question needs one of them, choose
  cannot_answer, say from when to when the prices go, and name one of the columns of SIGNALS that comes close. Never use a shorter period under the same name.
- With the daily prices, calculate windows such as lag() first and choose the days in an outer query, or earlier days are missing.
- Shares are stored under their exchange symbol, such as INFY for Infosys or SBIN for State Bank of India. The values that are
  listed for a large table are examples. Query for the symbol instead of saying that it is not there.
- Prices are in rupees. Show large amounts in crore and say so in the column name, such as turnover_crore. 1 crore is 100 lakh or
  10,000,000 rupees, so divide lakh ("lacs") by 100 and rupees by 10000000.
- Return the symbol, the day and the values that were compared, such as close next to high_20. Round percentages, ratios,
  averages and amounts in crore to 2 decimals. If you show a change over more than one day, also return possible_split.
- Sectors, indexes such as Nifty 50, company results and market value are only known if a table has them.
- A request to recommend or suggest shares, or to say which to buy, is answered with such a ranking of the past. Only what will happen, such as which
  share will rise tomorrow, and whether or when to buy or sell one certain share cannot be answered from past prices: choose cannot_answer
  and say in everyday words what can be looked up instead."""

ADJUSTING = """- ADJUSTED is the close adjusted for splits and bonus issues. Use it instead of CLOSE, and lag(ADJUSTED) for the day before, whenever days are
  compared, such as for falls, gains or the highest close. CLOSE is the price that was paid on that day. SIGNALS is adjusted already.
"""

ANSWER = """The rows come from daily share prices of an Indian stock exchange. More rules:
- Prices are in rupees: write "1,250.50 rupees", without a sentence about it. Name the trading day or the period of the figures once.
- These rows come from a table, not from a document, so never write square brackets, and do not say where the figures come from.
- The table stock_signals holds one row per share, about its newest trading day. So its rows and counts are about that day, also when the
  query does not filter by day.
- If up to 10 different shares are here, name all of them, each on its own line with the one figure it is ranked by. The limits of 3 items and
  90 words do not apply then.
- Never speak of a list or of signals, and never advise the reader to check or confirm something.
- A share that is 0 percent below its 52-week high closed at that high. Say "closed at its 52-week high" instead of "0.00% below".
- Write for someone who knows shares, not databases: "14-day RSI", "volume against the 20-day average". Never mention the query, a filter,
  a table, or a column name such as days_rising or rsi_14. If truncated is false, all rows are here, so never say that there may be more.
- If the question did not say how to rank or for which period, say in the first sentence what was taken, such as "ranked by price change over the last 12 months".
- Never recommend to buy, sell or hold, and never say what a price will do."""
SPLIT = """
- The price of a share in these rows once fell so much that a split or bonus issue can be the reason, and these prices may not be
  adjusted for it. Name that share and say so in one sentence."""
SERIES = """
- These rows are one share over time, and the reader sees them as a table and a chart. Do not list them. Write two or three sentences:
  from when to when they go, the highest and the lowest close with their days, and the last close."""
CHANGE = re.compile(r"pct|percent|change|gain|return|growth|fall|drop|loss", re.I)


ABOUT_SHARES = re.compile(r"\b(stocks?|shares?|scrips?|equit(y|ies)|nse|bse|nifty|sensex|markets?|invest\w*|traders?|trading|gainers?|losers?|multibaggers?|"
                          r"momentum|volatil\w*|bullish|bearish|breakouts?|rsi|52.week|(under|out)?perform\w*|returns?|buy|sell)\b", re.I)


def settled(text, signals):
    """Whether `text`, a question or what the model wants to ask back, is about shares. Then the usual meaning is taken and nobody is asked."""
    if not signals:
        return False
    measures = {name for name, *_ in signals.columns if "_" in name}
    return bool(ABOUT_SHARES.search(text) or _named_shares(text, signals)) or not measures.isdisjoint(re.findall(r"\w+", text.casefold()))


def in_words(text, signals):
    """A message for the reader without the names of columns."""
    for name, *_, meaning in signals.columns if signals else ():
        if "_" in name:
            text = re.sub(rf"\s*\([`'\"]?{name}[`'\"]?\)", "", text)
            text = re.sub(rf"[`'\"]?\b{name}\b[`'\"]?", re.split(r"[,.(]", meaning)[0].strip(), text)
    return re.sub(rf"(the )?\b({signals.name}|signals)( table| list)?\b", "the latest figures", text, flags=re.I) if signals else text


WISH = re.compile(r"\b(recommend\w*|suggest\w*|best|top|good|great|strong\w*|worst|bad|weak\w*|(out|under)?perform\w*|pick|(which|what)\b.*\b(buy|invest))\b", re.I)
AHEAD = re.compile(r"\b(will|tomorrow|next|future|going to|forecast\w*|predict\w*|target|time to|when)\b", re.I)
PERIOD = re.compile(r"\b(days?|daily|today|yesterday|weeks?|weekly|months?|monthly|quarters?|years?|yrs?|ytd|since|between|20\d\d|jan\w*|feb\w*|mar(ch)?|apr\w*|may|june?|july?|"
                    r"aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)\b", re.I)
MEASURE = re.compile(r"\b(momentum|volatil\w*|volumes?|turnover|deliver\w*|rsi|averages?|highs?|lows?|breakouts?|gainers?|losers?|growth|splits?|traded|ris(e|en|ing)|rose|fell|fall\w*)\b", re.I)
LAST_YEAR = re.compile(r"\b(last|previous|past)\s+((whole|full|calendar|entire|complete)\s+)*(year|yr)\b", re.I)
ROLLING = re.compile(r"\b(over|in|during|within|for|since)\s+(the\s+)?(last|past|previous)\s+(year|yr)\b|\b(last|past)\s+(1|one|12)\b", re.I)
ADVICE = re.compile(r"\b(recommend\w*|suggest\w*|buy|invest\w*|pick)\b", re.I)


DELIVERED = re.compile(r"\bdeliver(y|ies|ed|able)\b|\b(rising|strong\w*|steady|quiet\w*|sudden|increas\w*|weak\w*|more|jump in)\s+(\w+\s+)?buying\b|\bbuying\s+(is\s+)?(rising|support|interest|increas\w*|jump\w*)|\bbuyers\b|\baccumulat\w+", re.I)


def reading(question, signals, headers=()):
    """How to take a request such as "recommend good shares", which names no measure or period. Models refuse it or take the change of one day.

    `headers` are the columns of all tables.
    """
    if signals and DELIVERED.search(question) and not any("deliv" in header.casefold() for header in headers):  # Models take the volume for it, which says something else.
        return ("The question is about delivery, the part of the traded shares that buyers really took home, also if it only says buying. No table has figures about delivery. Choose cannot_answer. "
                "Say in message that delivery figures are not loaded, and which part of the question can be answered without them, such as the change in price or the volume against its average. "
                "Never use the volume as if it were delivery.")
    if not signals or not WISH.search(question) or AHEAD.search(question) or _named_shares(question, signals):
        return ""
    able = {name for name, *_ in signals.columns}
    change = next((name for name in ("change_1y_pct", "change_6m_pct", "change_3m_pct", "change_since_first_day_pct", "change_1m_pct", "change_5d_pct") if name in able), "change_pct")
    if MEASURE.search(question):  # Such as "strong stocks with high volume". What it names must not get lost behind the usual meaning.
        return (f"The question asks for shares by past prices and names what counts. Choose query, never cannot_answer. Every measure it names has to be in WHERE or ORDER BY. "
                f"Near the 52-week high: ORDER BY below_high_52w_pct. High volume: volume_ratio > 1. Good or strong next to it: {change} > 0, and weak: {change} < 0. "
                "Order by the measure it names. The reader is told separately that this is no advice.")
    ends = ends_of(signals.source)
    if ends and LAST_YEAR.search(question) and not ROLLING.search(question):
        year = ends[1].year - 1
        if ends[0] <= date(year, 1, 10):
            period = (f" Last year is {year}: use the query for all shares in a calendar year with {year}-01-01, {year}-12-31 and {year}-01-10, and not change_1y_pct, "
                      f"which is about the 12 months up to the newest day.")
        else:
            period = f" The prices only start on {ends[0]}, so there is no whole {year}. Rank by {change} and say so in the name of the column."
    else:
        period = "" if PERIOD.search(question) else f" It names no period, so rank by {change} and not by the change of one day."
    return ("The question asks for a ranking by past prices, also if it says recommend or buy. Answer it as if it said: which stocks had the highest, or for weak "
            f"ones the lowest, past return? So choose query, never cannot_answer. The reader is told separately that this is no advice.{period}")


def _named_shares(text, signals):
    return {symbol.casefold() for symbol in shares_in(signals.source)} & set(re.findall(r"[\w&-]+", text.casefold()))


def left_out(sql, rows):
    """What a ranking does not have, said by code because models mix it up. Nothing for a few shares that the question names."""
    if "stock_signals" not in sql.casefold() or rows < 3:
        return ""
    later = re.search(r"having\s+min\s*\(", sql, re.I)
    return f"Without funds (ETFs) and shares {'listed after the period began' if later else 'not traded on the newest day'}."


def answer_rules(result, sql="", question=""):
    """What to keep in mind when writing about rows with share prices."""
    changes = [i for i, name in enumerate(result["columns"]) if CHANGE.search(name)]
    halved = any(-100 <= (_number(row[i]) or 0) <= -50 for row in result["rows"] for i in changes)
    jumped = [i for i, name in enumerate(result["columns"]) if name.casefold() == "possible_split"]
    days = {row[i] for row in result["rows"] for i, value in enumerate(row) if isinstance(value, str) and re.match(r"\d{4}-\d\d", value)}
    names = {value for row in result["rows"] for value in row if isinstance(value, str) and not re.match(r"[-\d]", value)}
    series = len(result["rows"]) > 10 and len(days) >= len(result["rows"]) and len(names) < 2
    end = [*(["This shows past performance and is not advice to buy."] if ADVICE.search(question) and result["rows"] else []), *filter(None, [left_out(sql, len(result["rows"]))])]
    said = f'\n- End with exactly this and nothing after it: "{" ".join(end)}" Nowhere else say which shares were counted or left out, or that you cannot recommend.' if end else "\n- Do not say which shares or funds are left out."
    return ANSWER + said + (SERIES if series else "") + (SPLIT if halved or any(row[i] is not None for row in result["rows"] for i in jumped) else "")


def _number(value):
    """Decimals arrive as text."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _letters(header):
    return re.sub(r"[^a-z]", "", header.casefold())


def places(headers):
    """Where the known columns are."""
    found = {}
    for i, header in enumerate(headers):
        plain = _letters(header)
        for part, names in COLUMNS.items():
            if plain in names:
                found.setdefault(part, i)
        if ADJUSTED.search(plain) and "prev" not in plain:
            found.setdefault("adjusted", i)
    return found


def day_column(headers, types):
    """The trading day. A table can have other dates too, such as the day on which a row was added."""
    def rank(header):
        plain = _letters(header)
        return 0 if plain in DAYS else 1 if plain in STAMPS else 3 if ADDED.search(plain) else 2
    return min((h for h, kind in zip(headers, types) if kind in ("DATE", "TIMESTAMP")), key=rank, default=None)


NUMBERS = ("BIGINT", "DECIMAL", "DOUBLE")


def has_prices(headers, types):
    known = places(headers)
    return day_column(headers, types) is not None and "name" in known and all(part in known and types[known[part]].startswith(NUMBERS) for part in ("high", "low", "close"))


def daily(table):
    """Whether there is one price for each share and day. Hourly prices, futures and options have several. Judged by the rows that are known."""
    headers, known = table.headers, places(table.headers)
    day, name, close = headers.index(day_column(headers, table.types)), known["name"], known["close"]
    first, last = (table.remote["ranges"].get(headers[day]) or ("", "")) if table.remote else ("", "")
    if first[11:16] != last[11:16]:  # The rows of a large table are a sample, which can have a single hour of each day.
        return False
    terms = [i for i, header in enumerate(headers) if _letters(header) in TERMS]
    prices, times, several, contracts = {}, {}, 0, 0
    for row in table.rows:
        contracts += any(row[i] and row[i].strip(" -0.") for i in terms)
        if row[day] and row[close]:
            share = (row[name], row[known["series"]] if "series" in known else "", row[day][:10])
            several += prices.setdefault(share, row[close]) != row[close]
            times.setdefault(row[day][:10], []).append(row[day][11:16])
    compared = [set(found) for found in times.values() if len(found) > 1]
    if compared and sum(len(found) > 1 for found in compared) > len(compared) / 2:
        return False
    return max(several, contracts) <= len(table.rows) / 20


def _with_series(source):
    """The position of the series if they are those of the NSE. The groups of the BSE, such as A and B, are all shares."""
    at = places(source.headers).get("series")
    return at if at is not None and any(row[at] and row[at].strip() == "EQ" for row in source.rows) else None


def shares_in(source):
    """The symbols in the rows that are known, without bonds and funds."""
    at, name = _with_series(source), places(source.headers)["name"]
    return [row[name].strip() for row in source.rows if row[name] and (at is None or f"'{(row[at] or '').strip()}'" in STOCKS) and not is_fund(row[name].strip())]


def _has_funds(source):
    """The known rows of a large table are a sample, in which the few funds can be missing."""
    at = places(source.headers)["name"]
    return bool(source.remote) or any(row[at] and is_fund(row[at].strip()) for row in source.rows)


def _only_stocks(source):
    """The condition that leaves out bonds and funds, or nothing where it is not needed."""
    at = _with_series(source)
    if at is None:
        return ""
    series = _quoted(source.headers[at])
    return f"{f'trim({series})' if any(row[at] != (row[at] or '').strip() for row in source.rows) else series} IN {STOCKS}"


def _crore(source):
    """How much of the turnover column is one crore. Price times volume is never far from the turnover, so it tells the unit."""
    known = places(source.headers)
    if "volume" in known:
        cells = [[_number(row[known[part]]) for part in ("value", "close", "volume")] for row in source.rows[:2000]]
        ratios = [value / (close * volume) for value, close, volume in cells if value and close and volume]
        for size, rupees in ((10000000, 1), (100, 1e-5), (1, 1e-7)) if ratios else ():
            if 0.3 * rupees <= median(ratios) <= 3 * rupees:
                return size
    return 100 if re.search("lac|lakh", source.headers[known["value"]], re.I) else 10000000


def plan_rules(signals):
    """The rules with the names of the table they are about, so that the examples can be used as they are."""
    if not signals:
        return ""
    headers, numbers = signals.source.headers, _numbers(signals.source)
    known = {part: i for part, i in places(headers).items() if part in numbers or part == "name"}
    stocks = _only_stocks(signals.source)
    name, close, high, low = (_quoted(headers[known[part]]) for part in ("name", "close", "high", "low"))
    day, prices = _quoted(day_column(headers, signals.source.types)), _quoted(signals.source.name)
    longer, adjusting, adjusted = prices, "", ""
    if "adjusted" in known or "factor" in known:
        if "adjusted" in known:
            adjusted = _quoted(headers[known["adjusted"]])
            whole, factor = f"p.{adjusted}", f"p.{adjusted} / nullif(p.{close}, 0)"
        else:
            factor = f"p.{_quoted(headers[known['factor']])}"
            adjusted, whole = f"({close} * {factor[2:]})", f"(p.{close} * {factor})"
        group = f"p.{_quoted(headers[at])}, " if (at := _with_series(signals.source)) is not None else ""
        before, adjusting = "before", ADJUSTING
        history = longer = (f"(SELECT p.{name}, {group}p.{day}, {whole} AS {close}, p.{high} * {factor} AS {high}, p.{low} * {factor} AS {low}, "
                            f"coalesce(lag({whole}) OVER (PARTITION BY p.{name} ORDER BY p.{day}), {whole}) AS before FROM {prices} p{' WHERE ' * bool(stocks)}{stocks})")
    elif "previous" in known:
        before, history = _quoted(headers[known["previous"]]), prices
    else:
        before, history = "before", f"(SELECT *, coalesce(lag({close}) OVER (PARTITION BY {name} ORDER BY {day}), {close}) AS before FROM {prices}{' WHERE ' * bool(stocks)}{stocks})"
    total = "count(*) AS days"
    if "value" in known:
        total = f"round(sum({_quoted(headers[known['value']])}) / {_crore(signals.source)}, 2) AS turnover_crore"
    elif "volume" in known:
        total = f"sum({_quoted(headers[known['volume']])}) AS volume"
    real = {"TOTAL": total, "SIGNALS": signals.name, "SYMBOL": name, "DAY": day, "CLOSE": close, "HIGH": high, "LOW": low, "PRICES": prices, "BEFORE": before, "HISTORY": history, "LONGER": longer, "ADJUSTED": adjusted}
    return re.sub(rf"\b({'|'.join(real)})\b", lambda found: real[found[0]], PLAN.replace("ADJUSTING", adjusting).replace("STOCKS", " AND " * bool(stocks) + stocks)
                  .replace("FIRMS", f"\n  AND {name} IN (SELECT symbol FROM {signals.name})" if _has_funds(signals.source) else ""))


def overlooked(sql, signals):
    """A reminder for a query about the daily prices that would count bonds and funds as stocks. None if it is fine."""
    if not signals or signals.source.name not in (read := tables_in(sql)):
        return None
    headers, missing = signals.source.headers, []
    if stocks := _only_stocks(signals.source):
        series = headers[_with_series(signals.source)]
        if not re.search(rf"(?<!\w){re.escape(series)}(?!\w)", sql, re.I):
            missing.append(f"Add {stocks} to leave out bonds and the like.")
    if signals.name not in read and _has_funds(signals.source) and _compares_shares(sql, name := headers[places(headers)["name"]]):
        missing.append(f"Add {_quoted(name)} IN (SELECT symbol FROM {signals.name}) to leave out funds (ETFs), unless the question is about them.")
    return f"{signals.source.name} does not only have stocks. {' '.join(missing)}" if missing else None


def _compares_shares(sql, name):
    """Whether a query is about many shares and not about those that it names."""
    tree = sqlglot.parse_one(sql, read="duckdb")

    def is_name(node):
        return isinstance(node, exp.Column) and node.name.casefold() == name.casefold()
    named = any(any(map(is_name, condition.find_all(exp.Column))) and condition.find(exp.Literal) for condition in tree.find_all(exp.EQ, exp.In, exp.Like, exp.ILike))
    return not named


def _quoted(name):
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else '"' + name.replace('"', '""') + '"'


def price_tables(tables):
    """Those with one price for each share and day."""
    return [t for t in tables if has_prices(t.headers, t.types) and daily(t)]


DAYS_SHOWN = 50  # As many rows as the model gets to see of a result.


def hunts(signals, example=None, days=0):
    """Questions for the daily stock hunt, in groups. Only those that these measures can answer. `days` is the number of trading days, roughly."""
    able = {name for name, *_ in signals.columns}
    groups = [("Last trading day", [
        ("change_pct", "Which 10 stocks gained the most in percent on the last day?"),
        ("change_pct", "Which 10 stocks fell the most in percent on the last day?"),
        ("turnover_crore", "Which 10 stocks had the highest turnover on the last day?"),
        ("volume" if "turnover_crore" not in able else None, "Which 10 stocks had the highest volume on the last day?"),
        ("moved", "How many stocks rose and how many fell on the last day?"),
    ]), ("Find signals", [
        ("high_20", "Which stocks closed above their highest price of the previous 20 days on the last day?"),
        ("volume_ratio", "Which 10 stocks had the biggest jump in volume on the last day against their average of the previous 20 days?"),
        ("change_5d_pct", "Which stocks closed higher on each of the last 5 days?"),
        ("delivery_pct", "Which 10 stocks had the highest delivery percentage on the last day?"),
        ("rsi_14", "Which 10 stocks have the lowest 14-day RSI on the last day?"),
    ]), ("Over time", [
        ("change_since_first_day_pct" if "change_1y_pct" not in able else None, "Which 10 stocks gained the most in percent from the first to the last day?"),
        ("days_above_avg_50", "Which stocks crossed above their 50-day average on the last day?"),
        ("days_avg_50_above_200", "For which stocks did the 50-day average cross above the 200-day average in the last 5 days and is still above it?"),
        ("below_high_52w_pct", "Which 10 stocks closed nearest to their 52-week high on the last day?"),
        ("change_1y_pct", "Which 10 stocks gained the most in percent over the last year?"),
        ("growth_3y_pct", "Which 10 stocks grew the most per year over the last 3 years?"),
    ]), ("One stock", [
        ("close" if example and 1 < days <= DAYS_SHOWN else None, f"Show the closing price of {example} day by day"),
        ("close" if example and days > DAYS_SHOWN else None, f"Show the last closing price of {example} in each month"),
        ("close" if example and days > 1 else None, f"What were the 5 biggest one-day falls of {example} in percent?"),
    ])]
    groups = [{"title": title, "questions": [text for needed, text in asked if needed in able]} for title, asked in groups]
    return [group for group in groups if group["questions"]]


# ---- The usual measures for every share, calculated by tested code instead of by the model ----

NAME = "stock_signals"
YEAR_BEGAN, YEAR_TRADED = 335, 200  # A 52-week high needs a share that is that many days old, and a table with that many trading days of the last year.
RECENT = 400  # Calendar days. Enough for 200 trading days and a year.
# Name, type in DuckDB and in Postgres, the calendar days of prices it needs with some room for holidays, and what it means.
SIGNALS = [
    ("symbol", "VARCHAR", 0, "exchange symbol"),
    ("day", "DATE", 0, "the newest day in the table, the same for all rows"),
    ("close", "DECIMAL(38,2)", 0, "closing price in rupees"),
    ("previous_close", "DECIMAL(38,2)", 1, "closing price of the day before"),
    ("change_pct", "DECIMAL(38,2)", 1, "change of the day in percent, rounded, so a very small change shows as 0"),
    ("moved", "VARCHAR", 1, "rose, fell or unchanged, compared with previous_close"),
    ("volume", "BIGINT", 0, "shares traded that day"),
    ("turnover_crore", "DECIMAL(38,2)", 0, "traded value of that day in crore rupees"),
    ("delivery_pct", "DECIMAL(38,2)", 0, "part of the volume that was delivered, in percent"),
    ("days_rising", "BIGINT", 1, "days in a row with a higher close, up to this day. 0 if it did not rise"),
    ("days_falling", "BIGINT", 1, "days in a row with a lower close, up to this day"),
    ("high_20", "DECIMAL(38,2)", 30, "highest price of the 20 trading days before this one"),
    ("low_20", "DECIMAL(38,2)", 30, "lowest price of the 20 trading days before this one"),
    ("average_volume_20", "BIGINT", 30, "average volume of the 20 trading days before this one"),
    ("volume_ratio", "DECIMAL(38,2)", 30, "volume divided by average_volume_20, so 3 means three times as much as usual"),
    ("rsi_14", "DECIMAL(38,2)", 21, "relative strength index over 14 days with simple averages, 0 to 100"),
    ("avg_20", "DECIMAL(38,2)", 28, "average close of the last 20 trading days"),
    ("avg_50", "DECIMAL(38,2)", 74, "average close of the last 50 trading days"),
    ("avg_200", "DECIMAL(38,2)", 296, "average close of the last 200 trading days"),
    ("days_above_avg_50", "BIGINT", 76, "days in a row with the close above avg_50, counted for about 220 days at most. 1 means it crossed above on this day, 0 that it is not above"),
    ("days_avg_50_above_200", "BIGINT", 298, "days in a row with avg_50 above avg_200, counted for about 80 days at most. 1 means it crossed above on this day, 0 that it is not above"),
    ("high_52w", "DECIMAL(38,2)", 360, "highest price of the last 365 days, blank for a share with less than about a year of prices, and for all if the table has gaps"),
    ("low_52w", "DECIMAL(38,2)", 360, "lowest price of the last 365 days"),
    ("below_high_52w_pct", "DECIMAL(38,2)", 360, "how far the close is below high_52w, in percent of it. 0 is at the high"),
    ("change_5d_pct", "DECIMAL(38,2)", 7, "change over the last 5 trading days in percent"),
    ("change_1m_pct", "DECIMAL(38,2)", 31, "change over the last month in percent"),
    ("change_3m_pct", "DECIMAL(38,2)", 92, "change over the last 3 months in percent"),
    ("change_6m_pct", "DECIMAL(38,2)", 184, "change over the last 6 months in percent"),
    ("change_1y_pct", "DECIMAL(38,2)", 365, "change over the last year in percent"),
    ("growth_3y_pct", "DECIMAL(38,2)", 1096, "average growth per year over the last 3 years in percent"),
    ("growth_5y_pct", "DECIMAL(38,2)", 1827, "average growth per year over the last 5 years in percent"),
    ("first_day", "DATE", 1, "the first day in the table, if the share was traded then"),
    ("first_close", "DECIMAL(38,2)", 1, "closing price on first_day"),
    ("change_since_first_day_pct", "DECIMAL(38,2)", 1, "change from first_day to the newest day in percent"),
    ("possible_split", "DATE", 1, "last day within 13 months on which the close fell by more than 40 percent, which can be a split or a bonus issue"),
]
STORED = {"VARCHAR": "text", "DATE": "date", "BIGINT": "int8"}


@dataclass(frozen=True)
class Signals:
    """The measures of one table with share prices, as a table of their own."""
    name: str
    source: object  # The Table with the daily prices.
    columns: list  # Those that the history and the columns of the table allow.
    missing: list
    newer: str = ""  # Another table that goes on for a few more days.

    def described(self):
        note = f"Calculated from {self.source.name}. One row for each share traded on the newest day, without funds (ETFs){', bonds and the SME market' if _only_stocks(self.source) else ''}."
        if adjusted_by(self.source):
            note += " Prices are adjusted for splits and bonus issues."
        if self.newer:
            note += f" The newest day there is {ends_of(self.source)[1]}. {self.newer} has newer prices, but too few days for all measures."
        found = {"table": self.name, "rows": "one for each share", "note": note,
                 "columns": [{"name": name, "type": kind, "meaning": meaning} for name, kind, _, meaning in self.columns]}
        return found | ({"not_possible_yet": self.missing} if self.missing else {})

    def stored(self):
        """Names and types of the columns in Postgres."""
        return [(name, STORED.get(kind, "numeric")) for name, kind, *_ in self.columns]


def _numbers(source):
    """The known columns that hold numbers."""
    return {part for part, i in places(source.headers).items() if source.types[i].startswith(NUMBERS)}


def adjusted_by(source):
    """The column with the adjusted close, or with the factor for it, or None."""
    part = next((part for part in ("adjusted", "factor") if part in _numbers(source)), None)
    return source.headers[places(source.headers)[part]] if part else None


def columns_used(source):
    """What the measures are calculated from."""
    known = places(source.headers)
    parts = [part for part in ("name", "series", "isin", "high", "low", "close", "previous", "adjusted", *(["factor"] if "adjusted" not in known else []), "volume", "value", "delivery") if part in known]
    return [day_column(source.headers, source.types), *(source.headers[known[part]] for part in parts)]


def ends_of(table):
    """The first and the newest day with prices, or None if that took too long to find out."""
    headers, day = table.headers, day_column(table.headers, table.types)
    if table.remote:
        ends = table.remote["ranges"].get(day)
    else:
        at, close, series = headers.index(day), places(headers)["close"], _with_series(table)
        days = [row[at] for row in table.rows if row[at] and row[close] and (series is None or f"'{(row[series] or '').strip()}'" in STOCKS)]
        ends = days and [min(days), max(days)]
    return [date.fromisoformat(end[:10]) for end in ends] if ends else None


def trading_days(ends):
    """About how many trading days that are. Five of seven days, without counting holidays."""
    return round(((ends[1] - ends[0]).days + 1) * 5 / 7) or 1 if ends else 0


NEAR = 7  # Days. A table that ends so shortly before the newest one is still the better one if it allows more measures.


def _main(tables):
    """The table that questions about shares mean, and another one with newer days if there is one.

    It goes on until the newest day, or nearly so if only then the history is long enough, as in the first days of a table for a new year.
    A list of a few shares does not count next to a whole exchange.
    """
    def size(table):
        return table.remote["rows"] if table.remote else len(table.rows)
    largest, known = max(tables, key=size), [(t, ends) for t in tables if (ends := ends_of(t))]
    if not any(t is largest for t, _ in known):  # Nobody knows how far the largest one goes, which takes longest to find out.
        return largest, None
    shares = {id(t): size(t) / ((ends[1] - ends[0]).days + 1) for t, ends in known}
    known = [(t, ends) for t, ends in known if shares[id(t)] * 3 >= max(shares.values())]
    newest = max(ends[1] for _, ends in known)

    def worth(found):
        table, ends = found
        return sum(needed <= (ends[1] - ends[0]).days for _, _, needed, _ in SIGNALS), ends[1], size(table)
    table, ends = max((f for f in known if (newest - f[1][1]).days <= NEAR), key=worth)
    return table, next((t for t, (_, last) in known if last == newest), None) if ends[1] < newest else None


def signals_of(tables, taken):
    """The measures that can be calculated from `tables`, which all have share prices. None if there is no table."""
    if not tables:
        return None
    name = next(n for n in (NAME, *(f"{NAME}_{i}" for i in range(2, 99))) if n not in taken)
    source, newer = _main(tables)
    numbers, ends = _numbers(source), ends_of(source)
    span = (ends[1] - ends[0]).days if ends else 10_000
    if not source.remote:  # Days without prices are no history. 1.6 calendar days for each trading day leave room for holidays.
        at = source.headers.index(day_column(source.headers, source.types))
        span = min(span, int(1.6 * len({row[at][:10] for row in source.rows if row[at]})))
    given = {"previous_close", "change_pct", "moved"} if "previous" in numbers else set()  # Then one day is enough.
    needs = {"volume": "volume", "turnover_crore": "value", "delivery_pct": "delivery", "average_volume_20": "volume", "volume_ratio": "volume"}
    possible = [c for c in SIGNALS if needs.get(c[0]) is None or needs[c[0]] in numbers and (c[0] != "turnover_crore" or "volume" in numbers)]
    able = [c for c in possible if c[2] <= span or c[0] in given]
    return Signals(name, source, able, [c[0] for c in possible if c not in able], newer.name if newer else "")


def signals_sql(signals, source, cells):
    """One query for DuckDB and Postgres alike. `source` is the quoted table, `cells` has the typed expression of each of its columns."""
    headers, known = signals.source.headers, places(signals.source.headers)
    numbers = [i for i, kind in enumerate(signals.source.types) if kind.startswith(NUMBERS)]
    day = f"CAST({cells[headers.index(day_column(headers, signals.source.types))]} AS DATE)"

    def number(part):
        return f"CAST({cells[known[part]]} AS FLOAT8)" if known.get(part) in numbers else "CAST(NULL AS FLOAT8)"
    # How much splits and bonus issues after that day changed the price of a share. The previous close of the exchange is not adjusted on the day of a split.
    factor = f"coalesce({number('adjusted')} / nullif({number('close')}, 0), 1)" if known.get("adjusted") in numbers else f"coalesce(nullif({number('factor')}, 0), 1)" if known.get("factor") in numbers else None
    times, per = (f" * {factor}", f" / nullif({factor}, 0)") if factor else ("", "")
    previous = [f"max({column}) FILTER (WHERE r = 1)" for column in (("before", "previous") if factor else ("previous", "before"))]
    # Bonds and the like have the same symbols in other series. An exchange with other names for its series keeps all of them.
    stocks = ""
    if "series" in known:
        series = f"trim(CAST({cells[known['series']]} AS VARCHAR))"
        stocks = f" AND ({series} IN {STOCKS} OR NOT EXISTS (SELECT 1 FROM {source} WHERE {series} = 'EQ'))"
    window = "OVER (PARTITION BY symbol ORDER BY day DESC"

    def back(months):
        """The last close up to so many months ago, if it is not much older."""
        at = f"(newest - INTERVAL '{months} months')"
        return f"(array_agg(close ORDER BY day DESC) FILTER (WHERE day <= {at} AND day > {at} - INTERVAL '10 days'))[1]"

    def change(old):
        return f"(close / nullif({old}, 0) - 1) * 100"

    def growth(old, years):
        return f"(power(close / nullif({old}, 0), 1.0 / {years}) - 1) * 100"
    older = " OR ".join(f"(day <= newest - INTERVAL '{months} months' AND day > newest - INTERVAL '{months} months' - INTERVAL '10 days')" for months in (36, 60))
    values = {
        "symbol": "symbol", "day": "newest", "close": "close", "previous_close": "previous", "change_pct": change("previous"),
        "moved": "CASE WHEN close > previous THEN 'rose' WHEN close < previous THEN 'fell' WHEN close = previous THEN 'unchanged' END", "volume": "volume",
        # Some sources give rupees, others lakh or crore. Price times volume tells which, because it is never far from the turnover.
        "turnover_crore": "CASE WHEN value / nullif(close * volume, 0) BETWEEN 0.3 AND 3 THEN value / 10000000 WHEN value / nullif(close * volume, 0) BETWEEN 0.000003 AND 0.00003 "
                          "THEN value / 100 WHEN value / nullif(close * volume, 0) BETWEEN 0.00000003 AND 0.0000003 THEN value END",
        "delivery_pct": "delivery", "days_rising": "days_rising", "days_falling": "days_falling", "high_20": "high_20", "low_20": "low_20", "average_volume_20": "volume_20",
        "volume_ratio": "volume / nullif(volume_20, 0)", "rsi_14": "CASE WHEN rise + fall = 0 THEN NULL WHEN fall = 0 THEN 100 ELSE 100 - 100 / (1 + rise / fall) END",
        "avg_20": "a20", "avg_50": "a50", "avg_200": "a200", "days_above_avg_50": "days_50", "days_avg_50_above_200": "days_200", "high_52w": "CASE WHEN whole_year THEN high_year END", "low_52w": "CASE WHEN whole_year THEN low_year END",
        "below_high_52w_pct": "CASE WHEN whole_year THEN (1 - close / nullif(high_year, 0)) * 100 END", "change_5d_pct": change("close_5"), "change_1m_pct": change("close_1m"), "change_3m_pct": change("close_3m"),
        "change_6m_pct": change("close_6m"), "change_1y_pct": change("close_1y"), "growth_3y_pct": growth("close_3y", 3), "growth_5y_pct": growth("close_5y", 5),
        "first_day": "CASE WHEN close_first IS NOT NULL THEN oldest END", "first_close": "close_first", "change_since_first_day_pct": change("close_first"), "possible_split": "possible_split",
    }

    def shown(name, kind):
        value = values[name]
        if kind.startswith("DECIMAL"):
            return f"CAST(round(CAST({value} AS NUMERIC(30,8)), 2) AS {kind}) AS {name}"
        return f"CAST({f'round(CAST({value} AS NUMERIC(30,8)))' if kind == 'BIGINT' else value} AS {kind}) AS {name}"

    def full(rows, first, value):
        """Only if the share has all the days that the measure is about."""
        return f"CASE WHEN count(*) FILTER (WHERE r BETWEEN {first} AND {first + rows - 1} AND fresh) = {rows} THEN {value} FILTER (WHERE r BETWEEN {first} AND {first + rows - 1}) END"
    return f"""WITH xlai_bounds AS (SELECT min({day}) AS oldest, max({day}) AS newest FROM {source} WHERE {number("close")} > 0{stocks}),
xlai_typed AS (SELECT CAST({cells[known["name"]]} AS VARCHAR) AS symbol, {day} AS day, {number("high")}{times} AS high, {number("low")}{times} AS low, {number("close")}{times} AS close,
  {number("previous")}{times} AS previous, {number("volume")}{per} AS volume, {number("value")} AS value, {number("delivery")} AS delivery,
  {f"CAST({cells[known['isin']]} AS VARCHAR)" if "isin" in known else "CAST(NULL AS VARCHAR)"} AS isin FROM {source} WHERE {day} IS NOT NULL{stocks}),
xlai_prices AS (SELECT DISTINCT ON (symbol, day) xlai_typed.*, oldest, newest FROM xlai_typed CROSS JOIN xlai_bounds
  WHERE symbol IS NOT NULL AND close > 0 AND (day > newest - INTERVAL '{RECENT} days' OR day = oldest OR {older}) ORDER BY symbol, day, volume DESC NULLS LAST),
xlai_ranked AS (SELECT xlai_prices.*, day > newest - INTERVAL '{RECENT} days' AS fresh, row_number() {window}) AS r,
  CASE WHEN lead(day) {window}) > newest - INTERVAL '{RECENT} days' THEN lead(close) {window}) END AS before,
  CASE WHEN lead(day, 49) {window}) > newest - INTERVAL '{RECENT} days' THEN avg(CAST(close AS NUMERIC(30,6))) {window} ROWS BETWEEN CURRENT ROW AND 49 FOLLOWING) END AS a50,
  CASE WHEN lead(day, 199) {window}) > newest - INTERVAL '{RECENT} days' THEN avg(CAST(close AS NUMERIC(30,6))) {window} ROWS BETWEEN CURRENT ROW AND 199 FOLLOWING) END AS a200 FROM xlai_prices),
xlai_measured AS (SELECT symbol, max(isin) AS isin, min(day) AS began, count(*) FILTER (WHERE day > newest - INTERVAL '365 days') AS traded, max(newest) AS newest, max(oldest) AS oldest, max(close) FILTER (WHERE r = 1) AS close, coalesce({", ".join(previous)}) AS previous,
  max(volume) FILTER (WHERE r = 1) AS volume, max(value) FILTER (WHERE r = 1) AS value, max(delivery) FILTER (WHERE r = 1) AS delivery,
  min(r) FILTER (WHERE before IS NULL OR close <= before) - 1 AS days_rising, min(r) FILTER (WHERE before IS NULL OR close >= before) - 1 AS days_falling,
  {full(20, 2, "max(high)")} AS high_20, {full(20, 2, "min(low)")} AS low_20, {full(20, 2, "avg(volume)")} AS volume_20, {full(20, 1, "avg(close)")} AS a20,
  CASE WHEN count(before) FILTER (WHERE r <= 14) = 14 THEN avg(greatest(close - before, 0)) FILTER (WHERE r <= 14) END AS rise,
  CASE WHEN count(before) FILTER (WHERE r <= 14) = 14 THEN avg(greatest(before - close, 0)) FILTER (WHERE r <= 14) END AS fall,
  max(a50) FILTER (WHERE r = 1) AS a50, max(a200) FILTER (WHERE r = 1) AS a200,
  CASE WHEN count(a50) FILTER (WHERE r = 1) = 1 THEN coalesce(min(r) FILTER (WHERE close <= a50) - 1, count(a50)) END AS days_50,
  CASE WHEN count(a200) FILTER (WHERE r = 1) = 1 THEN coalesce(min(r) FILTER (WHERE a50 <= a200) - 1, count(a200)) END AS days_200,
  max(high) FILTER (WHERE day > newest - INTERVAL '365 days') AS high_year, min(low) FILTER (WHERE day > newest - INTERVAL '365 days') AS low_year,
  max(close) FILTER (WHERE r = 6 AND fresh) AS close_5, {back(1)} AS close_1m, {back(3)} AS close_3m, {back(6)} AS close_6m, {back(12)} AS close_1y, {back(36)} AS close_3y, {back(60)} AS close_5y,
  max(close) FILTER (WHERE day = oldest) AS close_first, max(day) FILTER (WHERE close < before * 0.6) AS possible_split
  FROM xlai_ranked GROUP BY symbol HAVING max(day) = max(newest)),
xlai_whole AS (SELECT xlai_measured.*, began <= newest - INTERVAL '{YEAR_BEGAN} days' AND max(traded) OVER () >= {YEAR_TRADED} AS whole_year FROM xlai_measured)
SELECT {", ".join(shown(name, kind) for name, kind, *_ in signals.columns)} FROM xlai_whole
WHERE trim(symbol) NOT IN ({", ".join(f"'{fund}'" for fund in sorted(FUNDS))}) AND NOT trim(symbol) ~ '{NAMES}' AND (isin IS NULL OR isin NOT LIKE 'INF%')"""
