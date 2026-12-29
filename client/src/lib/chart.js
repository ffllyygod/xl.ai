// Decide whether a result can be drawn, and how. Only complete results are drawn, never a cut-off part.
const CODE = /(^|[\s_-])(id|no|nr|number|code|zip|phone)$/i
const PERIOD = /(^|[\s_-])(year|quarter|month|week|day)$/i
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
const MAX_BARS = 40
const COUNT = /^(count|number) of |(^| )count$/i

export const spoken = name => name.replace(/_/g, ' ').trim().replace(/ (eur|usd|gbp|chf|inr)$/i, (_, unit) => ` in ${unit.toUpperCase()}`)

const month = text => /^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}$/i.test(text) ? MONTHS.indexOf(text.slice(0, 3).toLowerCase()) : -1
const day = text => /^\d{4}-\d{2}(-\d{2})?(T00:00:00.*)?$/.test(text) ? Date.parse(`${text.slice(0, 10)}${text.length === 7 ? '-01' : ''}T00:00:00Z`) : NaN

function dateLabels(times) {
  const monthly = times.every(t => new Date(t).getUTCDate() === 1)
  const format = new Intl.DateTimeFormat('en-GB', { ...(monthly ? {} : { day: 'numeric' }), month: 'short', year: 'numeric', timeZone: 'UTC' })
  return times.map(t => format.format(t))
}

// Positions in time for a column, or null when it does not hold one period per row.
function periods(name, values, numeric) {
  if (numeric) {
    if (!PERIOD.test(name)) return null
    const isMonth = /month$/i.test(name) && values.every(v => v >= 1 && v <= 12)
    return { at: values.map(Number), labels: values.map(v => isMonth ? MONTHS[v - 1][0].toUpperCase() + MONTHS[v - 1].slice(1) : String(v)) }
  }
  const days = values.map(v => day(String(v)))
  if (days.every(Number.isFinite)) return { at: days, labels: dateLabels(days) }
  const months = values.map(v => month(String(v)))
  return months.every(m => m >= 0) ? { at: months, labels: values.map(String), named: true } : null
}

const unique = values => values.every(v => v !== null && v !== '') && new Set(values).size === values.length
const steady = values => values.every((v, i) => !i || v <= values[i - 1]) || values.every((v, i) => !i || v >= values[i - 1])

export function chartOf(result) {
  if (!result || result.truncated || result.rows.length < 2) return null
  const { columns, numeric, rows } = result
  const column = i => rows.map(row => row[i])
  let label = null
  for (let i = 0; i < columns.length && !label; i++) {
    if (!unique(column(i))) continue
    const time = periods(columns[i], column(i), numeric[i])
    if (time || !numeric[i]) label = { name: time?.named ? 'month' : spoken(columns[i]).replace(/^sheet name$/, 'sheet'), columns: [i], time, texts: time?.labels ?? column(i).map(String) }
  }
  if (!label) {
    const text = columns.map((_, i) => i).filter(i => !numeric[i] && rows.some(row => row[i] !== null))
    const joined = rows.map(row => text.map(i => row[i]).filter(v => v !== null).join(', '))
    if (!text.length || text.length > 3 || !unique(joined)) return null
    label = { name: text.map(i => spoken(columns[i])).join(' and '), columns: text, time: null, texts: joined }
  }
  const measures = columns.map((name, i) => ({ name: spoken(name), column: i }))
    .filter(({ column: i }) => numeric[i] && !label.columns.includes(i) && !CODE.test(columns[i]) && !PERIOD.test(columns[i]))
  if (!measures.length) return null
  const line = Boolean(label.time) && rows.length > 2
  if (!line && rows.length > MAX_BARS) return null
  const points = label.texts.map((text, row) => ({ text, row, at: label.time?.at[row] ?? row }))
  if (line) points.sort((a, b) => a.at - b.at)
  // The rows usually come ordered by the figure that was asked for.
  const ordered = line ? -1 : measures.findIndex(m => rows.length > 2 && steady(column(m.column).map(Number)))
  // Otherwise a count next to another figure is usually only context.
  const first = ordered >= 0 ? ordered : measures.findIndex(m => !COUNT.test(m.name))
  return { kind: line ? 'line' : 'bars', label: label.name, points, measures, first: Math.max(0, first) }
}

// Round steps for an axis from `low` to `high`.
export function ticks(low, high, count = 4) {
  if (low === high) high = low + 1
  const raw = (high - low) / count
  const power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map(n => n * power).find(n => n >= raw * .999)
  const first = Math.floor(low / step + 1e-9)
  const last = Math.ceil(high / step - 1e-9)
  return Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(12)))
}

export function compact(value, largest) {
  if (largest < 10000) return new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 }).format(value)
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 2 }).format(value)
}
