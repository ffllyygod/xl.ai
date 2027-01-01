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

// Group the thousands of amounts in a sentence. Whole numbers stay, because they may be years or codes.
export const grouped = text => text.replace(/(?<![\w.,-])\d{4,}\.\d+(?![\w.]*\w)/g, formatNumber)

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
    const cell = labels.get(token) ?? numbers.get(normal(token.replace('%', ''))) ??
      numbers.get(`-${normal(token.replace('%', ''))}`) // "Fell 2.8 percent" stands for -2.8 in the rows.
    if (!cell) continue
    if (match.index > last) parts.push(text.slice(last, match.index))
    parts.push({ text: token, ...cell })
    last = match.index + token.length
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

// PDF text breaks lines at the page width. Join a full line with the next unless a sentence ended there.
export const unwrap = text => text.replace(/([^\n]{60,}[^\s.:;!?])\n(?=\S)/g, '$1 ')

// Split "[2]" and "[1, 3]" out of an answer. Numbers without a matching page stay text.
export function splitCitations(text, pages = []) {
  const parts = []
  let last = 0
  for (const match of text.matchAll(/\s*\[(\d+(?:\s*,\s*\d+)*)\]/g)) {
    const found = match[1].split(',').map(n => pages.find(p => p.number === Number(n)))
    if (found.some(p => !p)) continue
    if (match.index > last) parts.push(text.slice(last, match.index))
    parts.push(...found.map(page => ({ page })))
    last = match.index + match[0].length
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

export function citedPages(text, pages) {
  const cited = splitCitations(text, pages).filter(part => part.page).map(part => part.page)
  return [...new Set(cited)]
}

const FIGURE = /(?<![\w.,-])\d[\d,]*(?:\.\d+)?(?![\w-]|[.,]\d)/g
const isYear = text => /^(19|20)\d\d$/.test(text)

// Mark the figures on a page that the answer or its rows also contain. Years and single digits are too common.
export function markFigures(text, answer, result) {
  const known = new Set()
  const add = value => {
    for (const [token] of String(value).replace(/\[[\d, ]+\]/g, '').matchAll(FIGURE)) {
      if (normal(token).length > 1 && !isYear(token)) known.add(normal(token))
    }
  }
  add(answer)
  result?.rows.forEach(row => row.forEach((value, i) => { if (result.numeric[i] && value !== null) add(value) }))
  const parts = []
  let last = 0
  for (const match of text.matchAll(FIGURE)) {
    if (!known.has(normal(match[0]))) continue
    if (match.index > last) parts.push(text.slice(last, match.index))
    parts.push({ mark: match[0] })
    last = match.index + match[0].length
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

export const fileSize = bytes => bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${Number((bytes / 1048576).toFixed(1))} MB`
