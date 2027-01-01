const long = text => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${text}T00:00:00Z`))

// What the stock page shows, from what the server found out about the share prices.
export function huntOf({ table, first, last, days, groups, problem }) {
  const about = problem ? `How far your prices go back could not be read. ${problem}` :
    !table ? 'Connect a database or add a file with daily share prices. It needs columns for the symbol, the date, and the high, low and close.' :
      days ? `${days.toLocaleString('en-US')} trading ${days === 1 ? 'day' : 'days'} of prices, ${days === 1 ? long(last) : `from ${long(first)} to ${long(last)}`}. For study, not investment advice.` :
        'The table has no prices yet.'
  return { groups, about, ...(table && { first: table }) }
}
