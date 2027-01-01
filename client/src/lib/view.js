import { chartOf } from './chart.js'

// How a table is looked at: which days, what to find, how to group and sort. The server applies it to all rows.
const isDate = c => c.type === 'DATE' || c.type === 'TIMESTAMP'
export const isNumber = c => /^(BIGINT|DECIMAL|DOUBLE)/.test(c.type)
const CODE = /(^|[\s_-])(id|no|nr|number|code|zip|year|phone|token)$/i
const AMOUNT = /^(close|last)|total|amount|revenue|sales|cost|price|value/i

export const dateColumns = table => table.columns.filter(isDate).map(c => c.name)
export const measures = table => table.columns.filter(c => isNumber(c) && !CODE.test(c.name)).map(c => c.name)

// The number that a group is most likely about. Share prices have several, and the closing price is the usual one.
export const firstMeasure = table => {
  const names = measures(table)
  return names.find(n => /^cl(o|s)/i.test(n)) ?? names.find(n => /total|amount/i.test(n)) ?? names.find(n => AMOUNT.test(n)) ?? names[0] ?? null
}

// Every way to group, as the options of one list. Amounts are left out, because nearly every row would be a group.
export const groupings = table => table.columns.flatMap(c => isDate(c) ?
  [['day', 'day'], ['month', 'month'], ['year', 'year']].map(([by, word]) => ({ column: c.name, by, label: dateColumns(table).length > 1 ? `${c.name}, by ${word}` : word[0].toUpperCase() + word.slice(1) })) :
  c.type === 'VARCHAR' || c.type === 'BIGINT' && CODE.test(c.name) ? [{ column: c.name, by: 'value', label: c.name }] : [])

export const start = table => {
  const [day] = dateColumns(table)
  return { mode: table.daily && day ? 'one' : 'all', day: day ?? null, first: null, last: null, find: '', only: [], group: null, measure: firstMeasure(table), sort: null, down: false, offset: 0 }
}

// The same rows that came with the page, so nothing has to be fetched.
export const untouched = (view, table) => !table.database && !table.daily && JSON.stringify({ ...view, day: null, measure: null }) === JSON.stringify({ ...start(table), day: null, measure: null })

export function asked(view) {
  const days = view.mode === 'all' || !view.day ? null : view.mode === 'one' && !view.first ? { column: view.day, latest: true } :
    { column: view.day, first: view.first || null, last: (view.mode === 'one' ? view.first : view.last) || null }
  return { days, find: view.find.trim(), only: view.only, group: view.group && { column: view.group.column, by: view.group.by }, measure: view.group ? view.measure : null, sort: view.sort, down: view.down, offset: view.offset }
}

const fresh = { sort: null, down: false, offset: 0 }

// Dates are read from the latest back, names from A to Z.
export const groupBy = (view, group) => ({ ...view, ...fresh, group, down: Boolean(group && group.by !== 'value') })

// Opening one name shows all its days, because a single day would be a single row.
export const open = (view, group, value) => ({
  ...view, ...fresh, group: null, find: '', only: [...view.only.filter(o => o.column !== group.column || o.by !== group.by), { column: group.column, by: group.by, value }],
  ...(group.by === 'value' && view.mode === 'one' ? { mode: 'all', first: null, last: null } : {}),
})

// Numbers start with the largest, which is what people sort them for.
export const sortBy = (view, index, number) => ({ ...view, offset: 0, sort: index, down: view.sort === index ? !view.down : number })

// Until new rows arrive, the old headings stay on the page. A click on one of them means nothing once the grouping has changed.
export const sameColumns = (a, b) => a.group?.column === b.group?.column && a.group?.by === b.group?.by

// How a view can be drawn, or null. A group by date may be cut off, because it starts with the latest.
export function drawing(result, view) {
  const overTime = view.group && view.group.by !== 'value'
  const latest = overTime && !result.offset && !view.sort && view.down
  if (result.total > result.page && !latest) return null
  const named = view.group && view.measure ? result.columns.map((c, i) => i > 1 ? `${c.name} ${view.measure}` : c.name) : result.columns.map(c => c.name)
  const chart = chartOf({ columns: named, numeric: result.columns.map(isNumber), rows: result.rows })
  if (!chart) return null
  if (overTime) chart.points.sort((a, b) => String(result.rows[a.row][0]).localeCompare(String(result.rows[b.row][0])))
  const average = chart.measures.findIndex(m => view.group && m.name.startsWith('Average '))
  return average < 0 ? chart : { ...chart, first: average }
}

const plain = n => new Intl.NumberFormat('en-US').format(n)
export const position = (result, grouped) => {
  const word = grouped ? 'group' : 'row'
  if (!result.total) return `No ${word}s`
  if (result.total <= result.page) return `${plain(result.total)} ${word}${result.total === 1 ? '' : 's'}`
  return `${plain(result.offset + 1)} to ${plain(result.offset + result.rows.length)} of ${plain(result.total)} ${word}s`
}

export const longDay = text => new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${text}T00:00:00Z`))
