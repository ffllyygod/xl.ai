// Helpers for showing values as spreadsheet cells and tying answer text back to them.
export function columnLetter(index) {
  let name = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) name = String.fromCharCode(65 + (n - 1) % 26) + name
  return name
}

export const address = (row, column) => columnLetter(column) + (row + 2)

// Group thousands without converting exact decimal strings to floats.
export function formatNumber(value) {
  const text = typeof value === 'number' && !Number.isInteger(value) ? String(Number(value.toFixed(4))) : String(value)
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(text)
  return match ? match[1] + match[2].replace(/\B(?=(\d{3})+$)/g, ',') + (match[3] ?? '') : text
}

const normal = text => {
  const plain = text.replace(/,/g, '')
  return plain.includes('.') ? plain.replace(/\.?0+$/, '') : plain
}

const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// Split text into plain strings and {text, row, column} for values found in the result.
// A value that appears in several cells is not linked, because the source would be a guess.
export function linkCells(text, result, limit = 50) {
  if (!result) return [text]
  const numbers = new Map()
  const labels = new Map()
  result.rows.slice(0, limit).forEach((cells, row) => cells.forEach((value, column) => {
    if (value === null) return
    const [map, key] = result.numeric[column]
      ? [numbers, normal(formatNumber(value))]
      : [labels, String(value)]
    if (key.length < 3) return
    map.set(key, map.has(key) ? null : { row, column })
  }))
  const names = [...labels.keys()].filter(key => labels.get(key)).sort((a, b) => b.length - a.length).map(escape)
  const pattern = new RegExp(`${names.length ? `(?<![\\w-])(?:${names.join('|')})(?![\\w-])|` : ''}(?<![\\w.,-])-?\\d[\\d,]*(?:\\.\\d+)?%?(?![\\w-])`, 'g')
  const parts = []
  let last = 0
  for (const match of text.matchAll(pattern)) {
    const token = match[0].replace(/,$/, '')
    const cell = labels.get(token) ?? numbers.get(normal(token.replace('%', '')))
    if (!cell) continue
    if (match.index > last) parts.push(text.slice(last, match.index))
    parts.push({ text: token, ...cell })
    last = match.index + token.length
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}
