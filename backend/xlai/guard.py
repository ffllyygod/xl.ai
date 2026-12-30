"""Allow exactly one read-only SELECT over known tables. The engine is locked separately."""
import re

import sqlglot
from sqlglot import exp

ALLOWED = set("""
abs any_value arg_max arg_min array_agg avg between case cast ceil ceiling coalesce concat concat_ws contains
corr count count_if covar_pop covar_samp cume_dist current_date date date_add date_diff date_part date_sub
date_trunc datediff datepart datetrunc day dayname dayofmonth dayofweek dayofyear dense_rank ends_with epoch
exp extract filter first first_value floor greatest group_concat hour if ifnull isnan isodow julian lag last
last_day last_value lead least left length list listagg ln log log10 lower lpad ltrim make_date max max_by
median min min_by minute mod mode month monthname nth_value ntile nullif percent_rank percentile_cont
percentile_disc position pow power quantile quantile_cont quantile_disc quarter rank regexp_extract
regexp_like regexp_matches regexp_replace replace right round row_number rpad rtrim safe_divide sign split_part sqrt
starts_with stddev stddev_pop stddev_samp str_position strftime string_agg strptime strpos substr substring
sum time_to_str str_to_time timestamp_trunc trim trunc try_cast ts_or_ds_to_date upper var_pop var_samp variance week
weekofyear year and or xor not exists in
""".split())


INTERNAL = re.compile(r"(pg_|duckdb_|sqlite_|pragma_|information_schema)", re.I)


class SqlRejected(Exception):
    """The query is outside what a question may do. The message helps the model repair it."""


def _function_name(node):
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).casefold()


def tables_in(sql):
    """Names of everything a checked query reads."""
    return {table.name for table in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Table)} if sql else set()


def check(sql, tables):
    """Return the exact SQL to execute, regenerated from the checked syntax tree."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise SqlRejected(f"Could not parse the SQL: {str(error)[:200]}") from None
    if len(statements) != 1:
        raise SqlRejected("Write exactly one SELECT statement.")
    tree = statements[0]
    if not isinstance(tree, exp.Query) or tree.find(exp.DML, exp.DDL, exp.Command, exp.Into):
        # Select itself is a Query; anything that writes or configures is refused.
        raise SqlRejected("Only a read-only SELECT is allowed.")
    known = {t.casefold() for t in tables}
    local = {cte.alias.casefold() for cte in tree.find_all(exp.CTE)}
    if any(INTERNAL.match(name) for name in local - known):
        # Such a name would hide a read of the engine's own tables elsewhere in the query.
        raise SqlRejected("Give the WITH part another name.")
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or table.db or table.catalog:
            raise SqlRejected("Read only from the listed tables, without functions or schemas.")
        if table.name.casefold() not in known | local:
            raise SqlRejected(f"Unknown table {table.name}. Available: {', '.join(sorted(tables))}.")
    for node in tree.find_all(exp.Func):
        name = _function_name(node)
        if name not in ALLOWED:
            raise SqlRejected(f"Function {name} is not available.")
    return tree.sql(dialect="duckdb", comments=False)
