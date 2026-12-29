// Say in plain words what one call to the language model contained. The exact text is shown next to it.
const some = (count, word) => `${count} ${word}${count === 1 ? '' : 's'}`
const list = names => [...new Set(names)].join(', ')

export function summary({ purpose, messages }) {
  const data = JSON.parse(messages[1])
  const lines = []
  if (data.tables?.length) lines.push(`Column names, types, date ranges and short value lists of ${some(data.tables.length, 'table')}: ${list(data.tables.map(t => t.table))}`)
  if (data.documents?.length) lines.push(`Names of ${some(data.documents.length, 'document')}`)
  if (data.columns) lines.push(`${data.rows.length} of ${data.truncated && data.rows.length === data.row_count ? 'many' : data.row_count} result rows, with the query`)
  if (data.pages?.length) lines.push(`Text of ${some(data.pages.length, 'passage')}: ${list(data.pages.map(p => `${p.document} page ${p.page}`))}`)
  if (data.definitions?.length) lines.push(`${some(data.definitions.length, 'definition')}: ${list(data.definitions.map(d => d.term))}`)
  if (data.earlier?.length) lines.push(`${some(data.earlier.length, 'earlier question')} with ${data.earlier.length === 1 ? 'its answer' : 'their answers'}`)
  const failed = messages.slice(2).filter(text => text.startsWith('This SQL failed')).length
  if (failed) lines.push(`${some(failed, 'query').replace('querys', 'queries')} that failed a check`)
  return { title: purpose === 'plan' ? 'To plan the answer' : 'To write the answer', lines: ['The question and fixed instructions', ...lines] }
}

export const readable = text => {
  try { return JSON.stringify(JSON.parse(text), null, 1) } catch { return text }
}
