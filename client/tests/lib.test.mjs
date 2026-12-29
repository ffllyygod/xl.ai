import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { arrange, totals, views } from '../src/lib/field.js'
import { ask, createEventParser } from '../src/lib/events.js'
import { address, citedPages, columnLetter, formatNumber, linkCells, markFigures, splitCitations, unwrap } from '../src/lib/cells.js'

test('events survive any chunk boundary', () => {
  const stream = 'event: token\ndata: {"type":"token","text":"a\\nb"}\n\n: keep-alive\n\nevent: done\ndata: {"type":"done"}\n\n'
  for (let size = 1; size < 12; size++) {
    const seen = []
    const parse = createEventParser(event => seen.push(event))
    for (let i = 0; i < stream.length; i += size) parse(stream.slice(i, i + size))
    assert.deepEqual(seen, [{ type: 'token', text: 'a\nb' }, { type: 'done' }])
  }
})

test('addresses match a sheet with a header row', () => {
  assert.equal(columnLetter(0) + columnLetter(25) + columnLetter(26) + columnLetter(701), 'AZAAZZ')
  assert.equal(address(0, 1), 'B2')
})

test('numbers are grouped without losing digits', () => {
  assert.equal(formatNumber('12345678901234567890.10'), '12,345,678,901,234,567,890.10')
  assert.equal(formatNumber(-1234), '-1,234')
  assert.equal(formatNumber(18.333333333), '18.3333')
})

const result = {
  numeric: [false, true, true],
  rows: [['Brightwater Chemicals', '201297.84', 30], ['Kestrel Components', '55141.90', 30], ['Kestrel', '7', 45]],
}

test('answer values link to the one cell they came from', () => {
  const parts = linkCells('Brightwater Chemicals leads with 201,297.84, then 55141.9.', result)
  assert.deepEqual(parts, [
    { text: 'Brightwater Chemicals', row: 0, column: 0 }, ' leads with ',
    { text: '201,297.84', row: 0, column: 1 }, ', then ', { text: '55141.9', row: 1, column: 1 }, '.',
  ])
})

test('a percent sign stays with its figure', () => {
  const shares = { numeric: [true], rows: [['54.24']] }
  assert.deepEqual(linkCells('or 54.24% of it', shares), ['or ', { text: '54.24%', row: 0, column: 0 }, ' of it'])
})

test('uncertain matches stay plain text', () => {
  for (const text of ['30 days', '7 items', '201297', 'INV-201297.84', 'Kestrels']) {
    assert.deepEqual(linkCells(text, result), [text])
  }
  assert.deepEqual(linkCells('Kestrel Components', result)[0].row, 1)
})

const pages = [{ number: 1, document: 'a.pdf', page: 2 }, { number: 2, document: 'b.pdf', page: 1 }]

test('citations become pages and unknown numbers stay text', () => {
  assert.deepEqual(splitCitations('Notice is 90 days [2]. See [1, 2] and [7].', pages),
    ['Notice is 90 days', { page: pages[1] }, '. See', { page: pages[0] }, { page: pages[1] }, ' and [7].'])
  assert.deepEqual(citedPages('A [2] b [1][2]', pages).map(p => p.number), [2, 1])
  assert.deepEqual(splitCitations('No pages [1]'), ['No pages [1]'])
})

test('wrapped PDF lines are joined, headings and lists are not', () => {
  const long = 'The following unit prices are fixed for the full term. The Supplier may not'
  assert.equal(unwrap(`4. Prices\n${long}\ninvoice more.\nDrum: EUR 2`), `4. Prices\n${long} invoice more.\nDrum: EUR 2`)
})

test('a page marks only figures the answer or rows contain', () => {
  const marks = (text, answer, result) => markFigures(text, answer, result).filter(p => p.mark).map(p => p.mark)
  assert.deepEqual(marks('Drum: EUR 218.50. Tub: EUR 47.25. Term 2026.', 'In 2026', { numeric: [false, true], rows: [['x 47.25', '218.5']] }), ['218.50'])
  assert.deepEqual(marks('Up to EUR 20,000 within 120 days', '120 days [20]'), ['120'])
})

test('the field shows the same findings as the sample files', async () => {
  const { default: invoices } = await import('../src/lib/invoices.json', { with: { type: 'json' } })
  const csv = readFileSync(new URL('../../backend/samples/invoices.csv', import.meta.url), 'utf8').trim().split('\n').slice(1).map(l => l.split(','))
  assert.deepEqual(invoices.map(i => [i.id, i.supplier, i.price, i.total]), csv.map(c => [c[0], c[1], c[6], c[7]]))
  assert.equal(csv[76][0] + csv[76][6], 'INV-0077251.28') // Cell G78 on the home page.
  assert.equal(invoices.filter(views.over.found).length, 7)
  assert.equal(totals(invoices)[0].total, 201297.84)
  for (const name of Object.keys(views)) for (const portrait of [true, false]) {
    const places = new Set(arrange(invoices, name, portrait).map(b => `${b.x},${b.z}`))
    assert.equal(places.size, invoices.length) // No two blocks share a square.
  }
})

test('a silent connection ends with a message, a normal one does not', async t => {
  const frame = data => new TextEncoder().encode(`data: ${JSON.stringify(data)}\n\n`)
  const serve = script => t.mock.method(globalThis, 'fetch', async (_, { signal }) => new Response(new ReadableStream({
    start(stream) {
      signal.addEventListener('abort', () => stream.error(signal.reason))
      script(stream)
    },
  })))
  const run = (signal, seen = []) => ask('q', 't', e => seen.push(e.type), signal, { silence: 60 }).then(() => seen)

  serve(stream => stream.enqueue(frame({ type: 'step' })))
  await assert.rejects(run(), /connection was lost/)

  // Keep-alive comments count as life, and "done" ends the wait even if the server never closes.
  serve(stream => {
    for (const ms of [40, 80, 120]) setTimeout(() => stream.enqueue(new TextEncoder().encode(': ping\n\n')), ms)
    setTimeout(() => stream.enqueue(frame({ type: 'done' })), 150)
  })
  assert.deepEqual(await run(), ['done'])

  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('Failed to fetch') })
  await assert.rejects(run(), /connection was lost/)

  serve(() => {})
  const user = new AbortController()
  setTimeout(() => user.abort(), 10)
  await assert.rejects(run(user.signal), error => !/lost/.test(error.message))
})
