// Which files and tables a question may use. Sources that were left out are remembered, so that a new file counts as chosen.
export const chosen = (sources, left) => sources.filter(s => !left.has(s.id))

export function groups(sources, words = '') {
  const wanted = words.trim().toLowerCase(), found = new Map()
  for (const source of sources) {
    if (wanted && !`${source.name} ${source.group}`.toLowerCase().includes(wanted)) continue
    found.set(source.group, [...found.get(source.group) ?? [], source])
  }
  return [...found].map(([name, items]) => ({ name, items }))
}

export function summary(sources, left) {
  const used = chosen(sources, left)
  if (used.length === sources.length) return `all ${sources.length} sources`
  if (!used.length) return 'no source chosen'
  const names = used.slice(0, 2).map(s => s.name).join(', ')
  return `${used.length} of ${sources.length}: ${names}${used.length > 2 ? ` and ${used.length - 2} more` : ''}`
}

// After the data was loaded again, a source that was replaced has a new id but the same name. It stays left out.
export function carry(left, before, after) {
  const same = s => JSON.stringify([s.group, s.name])
  const names = new Set(before.filter(s => left.has(s.id)).map(same))
  return new Set(after.filter(s => names.has(same(s))).map(s => s.id))
}

export const without = (left, ids) => new Set([...left].filter(id => !ids.includes(id)))

// Passwords often contain signs that have a meaning in an address, so every part is escaped.
export function addressOf({ host, port, database, user, password }) {
  const part = text => encodeURIComponent(text.trim())
  return `postgresql://${part(user)}:${encodeURIComponent(password)}@${host.trim()}:${port.trim() || '5432'}/${part(database)}`
}

export const placeKey = table => JSON.stringify([table.schema, table.name])
export const fullName = table => table.schema === 'public' ? table.name : `${table.schema}.${table.name}`
export const about = ({ rows, view }) => rows === null || view && !rows ? view ? 'view' : '' : `about ${rows.toLocaleString('en-US')} ${rows === 1 ? 'row' : 'rows'}`

export const READER = `CREATE ROLE xlai_reader LOGIN PASSWORD 'choose-a-long-password';
GRANT USAGE ON SCHEMA public TO xlai_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO xlai_reader;`

const amount = n => `${n.toLocaleString('en-US')} ${n === 1 ? 'row' : 'rows'}`
const longDay = text => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${text}T00:00:00Z`))

// What a sync found, one line for each table.
export function synced({ tables, gone }) {
  const lines = tables.map(({ name, rows, added, about, newest }) => `${name}: ${about === undefined ? amount(rows) : `about ${amount(about)}`}${
    added ? `, ${Math.abs(added).toLocaleString('en-US')} ${added > 0 ? 'more' : 'fewer'} than before` : ''}${newest ? `, newest day ${longDay(newest)}` : ''}`)
  return gone.length ? [...lines, `Not found anymore: ${gone.join(', ')}. Choose the tables again with “Change tables”.`] : lines
}
