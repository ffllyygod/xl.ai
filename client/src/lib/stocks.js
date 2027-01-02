const long = text => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${text}T00:00:00Z`))

// What the stock page shows, from what the server found out about the share prices.
// `shared` prices belong to the site, so the reader cannot connect or change anything.
export function huntOf({ table, first, last, groups, problem, unfit, adjusted }, shared = false) {
  const about = shared && (problem || !table) ? problem ?? 'There are no share prices here at the moment.' : problem ? `How far your prices go back could not be read. ${problem}` :
    unfit ? 'Your price tables have several prices for a share on one day. That happens with hourly prices, futures and options, or two exchanges in one table. The stock hunt needs one price a day.' :
      !table ? 'Connect a database or add a file with daily share prices. It needs columns for the symbol, the date, and the high, low and close.' :
        !groups.length ? 'The table has no prices yet.' :
          `Daily prices ${!last ? 'from your table' : first === last ? `of ${long(last)}` : `from ${long(first)} to ${long(last)}`}${adjusted === undefined ? '' : adjusted ? `, adjusted for splits and bonuses with “${adjusted}”` : ', not adjusted for splits and bonuses'}. For study, not investment advice.`
  return { groups, about, ...(table && { first: table }) }
}
