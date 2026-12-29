// Where each invoice stands in the field, how tall it is and whether it answers the question.
const SUPPLIER_LANES = 6

export const euro = value => Number(value).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function totals(invoices) {
  const sums = new Map()
  for (const { supplier, total } of invoices) sums.set(supplier, (sums.get(supplier) ?? 0) + Math.round(total * 100))
  return [...sums].map(([supplier, cents]) => ({ supplier, total: cents / 100 })).sort((a, b) => b.total - a.total)
}

export const views = {
  all: { measure: i => Number(i.total), found: () => false },
  over: { measure: i => Number(i.over), found: i => Number(i.over) > 0, only: true },
  late: { measure: i => i.late, found: i => i.late > 10, only: true },
  spend: { measure: i => Number(i.total), found: (i, top) => i.supplier === top, lanes: true },
}

// Cells are whole numbers on the sheet, so every block sits exactly in a square of the floor grid.
export function arrange(invoices, name, portrait) {
  const view = views[name]
  const ranking = totals(invoices).map(t => t.supplier)
  const max = Math.max(...invoices.map(view.measure))
  const filled = new Map()
  return invoices.map((invoice, n) => {
    const found = view.found(invoice, ranking[0])
    let along, across
    if (view.lanes) {
      const lane = ranking.indexOf(invoice.supplier)
      along = filled.get(lane) ?? 0
      filled.set(lane, along + 1)
      along -= 14
      across = SUPPLIER_LANES / 2 - 1 - lane // The biggest supplier stands in front.
    } else {
      const depth = portrait ? 12 : 6
      along = Math.floor(n / depth) - (portrait ? 5 : 11)
      across = n % depth - depth / 2
    }
    const height = view.only && !found ? .05 : .16 + (portrait ? 2.9 : 2.3) * Math.sqrt(view.measure(invoice) / max)
    return { x: portrait ? across : along, z: portrait ? along : across, height, found }
  })
}
