const long = text => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${text}T00:00:00Z`))

// What the stock page shows, from what the server found out about the share prices.
export function huntOf({ table, first, last, groups, problem, unfit }) {
  const about = problem ? `How far your prices go back could not be read. ${problem}` :
    unfit ? 'Your price tables do not have one price for each share and day. Hourly prices, futures and options are not part of the stock hunt yet.' :
      !table ? 'Connect a database or add a file with daily share prices. It needs columns for the symbol, the date, and the high, low and close.' :
        !groups.length ? 'The table has no prices yet.' :
          `Daily prices ${!last ? 'from your table' : first === last ? `of ${long(last)}` : `from ${long(first)} to ${long(last)}`}. For study, not investment advice.`
  return { groups, about, ...(table && { first: table }) }
}
