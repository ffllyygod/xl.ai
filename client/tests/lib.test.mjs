import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { arrange, totals, views } from '../src/lib/field.js'
import { chartOf, compact, ticks } from '../src/lib/chart.js'
import { summary } from '../src/lib/sent.js'
import { ask, createEventParser } from '../src/lib/events.js'
import { setup } from '../src/lib/connect.js'
import { about, addressOf, carry, chosen, groups, summary as sourcesUsed, synced, without } from '../src/lib/sources.js'
import { called, cheaper, described, money, seconds, timeline } from '../src/lib/trace.js'
import { apply, begin } from '../src/lib/turn.js'
import { asked, drawing, firstMeasure, groupings, open as openGroup, position, sortBy, start, untouched } from '../src/lib/view.js'
import { remember, signedInBefore } from '../src/lib/visit.js'
import { address, citedPages, columnLetter, formatNumber, grouped, linkCells, markFigures, splitCitations, unwrap } from '../src/lib/cells.js'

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

test('a fall leads to its negative cell', () => {
  const change = { columns: ['change'], numeric: [true], rows: [['-2.81'], ['3.10']] }
  assert.deepEqual(linkCells('fell 2.81 percent', change)[1], { text: '2.81', row: 0, column: 0 })
  assert.deepEqual(linkCells('fell 3.1 percent', change)[1], { text: '3.1', row: 1, column: 0 })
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
  assert.deepEqual(invoices.map(i => [i.id, i.supplier, i.price, i.total, i.month]), csv.map(c => [c[0], c[1], c[6], c[7], Number(c[3].slice(5, 7))]))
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

const table = (columns, numeric, rows, truncated = false) => ({ columns, numeric, rows, truncated })

test('results over time become lines in the order of time', () => {
  const months = chartOf(table(['month', 'spend_eur'], [false, true], [['2026-03-01T00:00:00', '5.10'], ['2026-01-01', '9.00'], ['2026-02-01', '7']]))
  assert.deepEqual([months.kind, months.label, months.points.map(p => p.text), months.points[0].row], ['line', 'month', ['Jan 2026', 'Feb 2026', 'Mar 2026'], 1])
  assert.deepEqual(chartOf(table(['sheet_name', 'net'], [false, true], [['January', 1], ['March', 3], ['February', 2]])).points.map(p => p.text), ['January', 'February', 'March'])
  assert.deepEqual(chartOf(table(['month', 'net'], [true, true], [[1, 1], [2, 3], [3, 2]])).points.map(p => p.text), ['Jan', 'Feb', 'Mar'])
  assert.equal(chartOf(table(['Day', 'net'], [false, true], [['2026-01-01', 1], ['2026-01-09', 3], ['2026-01-02', 2]])).points[1].text, '2 Jan 2026')
})

test('other results become bars of the figure they are sorted by', () => {
  const spend = chartOf(table(['month', 'invoice_count', 'total_eur'], [false, true, true], [['2026-01', 5, 9], ['2026-02', 7, 3], ['2026-03', 6, 8]]))
  assert.equal(spend.measures[spend.first].name, 'total in EUR')
  const bars = chartOf(table(['supplier', 'invoice_no', 'invoices', 'total'], [false, true, true, true], [['A', 7, 3, 90], ['B', 8, 9, 50], ['C', 2, 4, 10]]))
  assert.deepEqual([bars.kind, bars.measures.map(m => m.name), bars.first], ['bars', ['invoices', 'total'], 1])
  const pairs = chartOf(table(['supplier', 'item', 'n'], [false, false, true], [['A', 'x', 1], ['A', 'y', 2], ['B', 'x', 3]]))
  assert.deepEqual([pairs.label, pairs.points[1].text], ['supplier and item', 'A, y'])
})

test('what cannot be drawn honestly is not drawn', () => {
  const rows = [['A', 1], ['B', 2]]
  for (const result of [null, table(['s', 'n'], [false, true], rows, true), table(['s', 'n'], [false, true], [rows[0]]), table(['s', 'id'], [false, true], rows),
    table(['s', 'n'], [false, true], [['A', 1], ['A', 2]]), table(['s', 't'], [false, false], [['A', 'x'], ['B', 'y']]),
    table(['s', 'n'], [false, true], Array.from({ length: 41 }, (_, i) => [`r${i}`, i]))]) assert.equal(chartOf(result), null)
})

test('axis steps are round and cover the values', () => {
  assert.deepEqual(ticks(0, 38000), [0, 10000, 20000, 30000, 40000])
  assert.deepEqual(ticks(0, .3), [0, .1, .2, .3])
  assert.deepEqual(ticks(-5, 12), [-5, 0, 5, 10, 15])
  assert.deepEqual([compact(20000, 40000), compact(2500, 7500)], ['20K', '2,500'])
})

test('the summary of a call says how many rows and pages left', () => {
  const answer = summary({ purpose: 'answer', messages: ['rules', JSON.stringify({ question: '?', columns: ['a'], rows: [[1], [2]], row_count: 2, truncated: false, pages: [{ document: 'c.pdf', page: 2 }] })] })
  assert.deepEqual(answer, { title: 'To write the answer', lines: ['The question and fixed instructions', '2 of 2 result rows, with the query', 'Text of 1 passage: c.pdf page 2'] })
  const plan = summary({ purpose: 'plan', messages: ['rules', JSON.stringify({ tables: [{ table: 'pay' }], definitions: [{ term: 'net' }] }), 'This SQL failed. Fix it.'] })
  assert.equal(plan.lines.length, 4)
})

test('a mistake in our own code is not called a lost connection', async t => {
  const reply = () => new Response('data: {"type":"done"}\n\n', { headers: { 'Content-Type': 'text/event-stream' } })
  t.mock.method(globalThis, 'fetch', async () => reply())
  await assert.rejects(ask('hello', 't', () => { throw new TypeError('ours') }), /ours/)
  globalThis.fetch.mock.mockImplementation(async () => { throw new TypeError('Failed to fetch') })
  await assert.rejects(ask('hello', 't', () => {}), /connection was lost/)
})

test('amounts in a sentence are grouped, years and codes are not', () => {
  assert.equal(grouped('INV-0077 of 2026: EUR 47512.03, then 1234567.80 and 12,940.35.'), 'INV-0077 of 2026: EUR 47,512.03, then 1,234,567.80 and 12,940.35.')
  assert.equal(grouped('version 1234.5.6, code A1234.50, 1234.50kg, 950.25'), 'version 1234.5.6, code A1234.50, 1234.50kg, 950.25')
})

test('a turn keeps every step it went through', () => {
  const turn = ['Planning', 'Running'].reduce((t, label) => apply(t, { type: 'step', label }), begin(1, 'q'))
  assert.deepEqual([turn.steps, turn.step], [['Planning', 'Running'], 'Running'])
})

test('a trace gives each model call to its own step', () => {
  const call = { purpose: 'plan', model: 'm', start: 0, seconds: 1, input: 900, output: 50, error: null }
  const trace = { seconds: 4, input: 1800, output: 100, spans: [{ id: 'plan', start: 0, seconds: 2 }, { id: 'query', start: 2, seconds: .01 }, { id: 'answer', start: 2.01, seconds: 1.99 }],
    calls: [{ ...call, step: 0, input: null, output: null, error: 'TimeoutError' }, { ...call, step: 0 }, { ...call, step: 2, start: 2.0099 }] }
  assert.deepEqual(timeline(trace).map(s => [s.left, s.input, s.failed]), [[0, 900, 1], [50, null, 0], [50.24999999999999, 900, 0]])
  assert.equal(described(trace), '3 model calls, 1,800 tokens read and 100 written.')
  assert.equal(described({ seconds: 1, input: null, output: null, calls: [call] }), '1 model call.')
  assert.deepEqual([seconds(null), seconds(.02), seconds(12.6)], ['', 'under 0.1 s', '13 s'])
})

test('a trace adds up what each step cost', () => {
  const call = { step: 0, model: 'maker/small', input: 900, output: 50, cached: 800, cost: .0003, error: null }
  const trace = { seconds: 2, spans: [{ id: 'plan', start: 0, seconds: 1 }, { id: 'query', start: 1, seconds: 1 }], calls: [{ ...call, model: 'maker/large', input: null, output: null, cached: null, cost: null, error: 'TimeoutError' }, call] }
  assert.deepEqual(timeline(trace).map(s => [s.cost, s.cached]), [[.0003, 800], [null, null]])
  assert.deepEqual(called(trace), ['small'])
  assert.deepEqual([{ cost: .0003, list: .0045 }, { cost: .0003, list: .0003 }, { cost: .0003 }, { cost: null, list: null }].map(cheaper), [true, false, false, false])
  assert.deepEqual([0, .0000032, .00114, .0999, 1.139, 25].map(money), ['$0', '$0.0000032', '$0.0011', '$0.10', '$1.14', '$25.00'])
})

test('the texts that connect an assistant carry the address and the key', () => {
  const own = setup('https://x.example', 'xl_abc')
  assert.equal(own.command, 'claude mcp add --transport http xl-ai https://x.example/api/mcp --header "Authorization: Bearer xl_abc"')
  assert.equal(JSON.parse(own.config).mcpServers['xl-ai'].headers.Authorization, 'Bearer xl_abc')
  const demo = setup('https://x.example', null)
  assert.ok(!demo.command.includes('Bearer') && !demo.config.includes('Bearer'))
})

test('a question uses every source except those left out', () => {
  const sources = [['1', 'a.csv', 'Files'], ['2', 'b.pdf', 'Files'], ['3', 'orders', 'Shop'], ['4', 'returns', 'Shop']].map(([id, name, group]) => ({ id, name, group }))
  assert.equal(sourcesUsed(sources, new Set()), 'all 4 sources')
  assert.equal(sourcesUsed(sources, new Set(['1'])), '3 of 4: b.pdf, orders and 1 more')
  assert.equal(sourcesUsed(sources, new Set(['1', '2', '3', '4'])), 'no source chosen')
  assert.deepEqual(chosen([...sources, { id: '5' }], new Set(['1', '2', '3', 'gone'])).map(s => s.id), ['4', '5'])
  assert.deepEqual([...without(new Set(['1', '2']), ['2'])], ['1'])
  assert.deepEqual(groups(sources, 'shop').map(g => [g.name, g.items.length]), [['Shop', 2]])
  assert.deepEqual(groups(sources, 'B.').map(g => g.items[0].name), ['b.pdf'])
})

test('a source that was replaced stays left out, and a removal never brings one back', () => {
  const [a, b, c] = ['a', 'b', 'c'].map(name => ({ id: name + 1, name, group: 'Files' }))
  assert.deepEqual([...carry(new Set(['b1']), [a, b], [a, { ...b, id: 'b2' }, c])], ['b2'])
  assert.deepEqual([...carry(new Set(['b1']), [a, b], [b])], ['b1'])
  assert.deepEqual([...carry(new Set(['b1']), [a, b], [a])], [])
})

test('a sync says what it found in each table', () => {
  assert.deepEqual(synced({ gone: [], tables: [
    { name: 'prices', rows: 61234, added: 2310, newest: '2027-01-01' }, { name: 'rates', rows: 1, added: -2, newest: null },
    { name: 'orders', rows: 20, added: 0, newest: '2026-02-10' }, { name: 'equity_daily', about: 749105, newest: '2027-01-01' }] }), [
    'prices: 61,234 rows, 2,310 more than before, newest day 1 January 2027', 'rates: 1 row, 2 fewer than before',
    'orders: 20 rows, newest day 10 February 2026', 'equity_daily: about 749,105 rows, newest day 1 January 2027'])
  assert.match(synced({ tables: [], gone: ['old'] })[0], /^Not found anymore: old\./)
})

test('a database address survives any password', () => {
  const address = addressOf({ host: ' db.example.com ', port: '', database: 'my shop', user: 'ann', password: ' p@ss/w:rd#?% ' })
  assert.equal(address, 'postgresql://ann:%20p%40ss%2Fw%3Ard%23%3F%25%20@db.example.com:5432/my%20shop')
  assert.equal(about({ rows: 1234 }), 'about 1,234 rows')
  assert.equal(about({ rows: null }), '')
  assert.equal(about({ rows: null, view: true }), 'view')
  assert.equal(about({ rows: 3260000 }), 'about 3,260,000 rows')
})

const SHARES = { name: 'equity', file: 'equity', database: 'nse', daily: true, rows: 200000, preview: [], columns: [
  { name: 'symbol', type: 'VARCHAR' }, { name: 'trade_date', type: 'DATE' }, { name: 'open', type: 'DECIMAL(38,2)' }, { name: 'close', type: 'DECIMAL(38,2)' }, { name: 'volume', type: 'BIGINT' }] }

test('share prices open on their latest day, other tables on all rows', () => {
  assert.deepEqual(asked(start(SHARES)).days, { column: 'trade_date', latest: true })
  const other = { ...SHARES, daily: false, database: undefined }
  assert.equal(asked(start(other)).days, null)
  assert.equal(untouched(start(other), other), true)
  assert.equal(untouched({ ...start(other), find: 'x' }, other), false)
  assert.equal(untouched(start(SHARES), SHARES), false)
})

test('a table offers groups that make sense', () => {
  assert.deepEqual(groupings(SHARES).map(g => g.label), ['symbol', 'Day', 'Month', 'Year'])
  assert.equal(firstMeasure(SHARES), 'close')
  assert.equal(firstMeasure({ columns: [{ name: 'invoice_id', type: 'BIGINT' }, { name: 'qty', type: 'BIGINT' }, { name: 'unit_price', type: 'DECIMAL(38,2)' }, { name: 'total_eur', type: 'DECIMAL(38,2)' }] }), 'total_eur')
  assert.equal(firstMeasure({ columns: [{ name: 'name', type: 'VARCHAR' }] }), null)
})

test('opening one company shows all its days, opening a day keeps the other choices', () => {
  const view = { ...start(SHARES), group: { column: 'symbol', by: 'value' }, sort: 3, offset: 50 }
  const one = asked(openGroup(view, view.group, 'STK1'))
  assert.deepEqual([one.days, one.group, one.only, one.sort, one.offset], [null, null, [{ column: 'symbol', by: 'value', value: 'STK1' }], null, 0])
  const month = openGroup(openGroup(view, view.group, 'STK1'), { column: 'trade_date', by: 'month' }, '2026-12')
  assert.equal(month.only.length, 2)
  assert.equal(openGroup(month, { column: 'symbol', by: 'value' }, 'STK2').only.length, 2)
})

test('sorting starts with the largest number and turns on the second click', () => {
  const view = { ...start(SHARES), offset: 100 }
  assert.deepEqual([sortBy(view, 3, true).down, sortBy(view, 0, false).down, sortBy(sortBy(view, 3, true), 3, true).down, sortBy(view, 3, true).offset], [true, false, false, 0])
})

test('a group over time is drawn from the first to the last, even when only the latest fit', () => {
  const columns = [{ name: 'trade_date', type: 'VARCHAR' }, { name: 'Rows', type: 'BIGINT' }, ...['Lowest', 'Average', 'Highest', 'Total'].map(name => ({ name, type: 'DECIMAL' }))]
  const view = { ...start(SHARES), group: { column: 'trade_date', by: 'day' }, down: true }
  const result = { columns, rows: [['2026-12-03', '1', '3', '3', '3', '3'], ['2026-12-02', '1', '2', '2', '2', '2'], ['2026-12-01', '1', '1', '1', '1', '1']], total: 900, page: 400, offset: 0 }
  const chart = drawing(result, view)
  assert.deepEqual([chart.kind, chart.points.map(p => p.row), chart.measures[chart.first].name], ['line', [2, 1, 0], 'Average close'])
  assert.equal(drawing(result, { ...view, sort: 3 }), null)
  assert.equal(drawing({ ...result, rows: result.rows.map(r => [r[0].slice(0, 4) + r[0].slice(9), ...r.slice(1)]), total: 3 }, { ...view, group: { column: 'trade_date', by: 'year' } }).points[0].row, 2)
  assert.equal(drawing(result, { ...view, group: { column: 'symbol', by: 'value' } }), null)
})

test('the position says how much there is', () => {
  const page = { page: 50, offset: 50, total: 2500, rows: Array(50) }
  assert.equal(position(page, false), '51 to 100 of 2,500 rows')
  assert.equal(position({ ...page, total: 1, offset: 0, rows: [1] }, true), '1 group')
  assert.equal(position({ ...page, total: 0, rows: [] }, false), 'No rows')
})

test('the home page knows a signed-in visitor, and works without storage', () => {
  const held = new Map()
  const store = { getItem: k => held.get(k) ?? null, setItem: (k, v) => held.set(k, v), removeItem: k => held.delete(k) }
  assert.equal(signedInBefore(store), false)
  remember(true, store)
  assert.equal(signedInBefore(store), true)
  remember(false, store)
  assert.equal(signedInBefore(store), false)
  const closed = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } }
  remember(true, closed)
  assert.equal(signedInBefore(closed), false)
})
