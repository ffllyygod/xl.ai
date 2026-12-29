import test from 'node:test'
import assert from 'node:assert/strict'
import { createEventParser } from '../src/lib/events.js'
import { address, columnLetter, formatNumber, linkCells } from '../src/lib/cells.js'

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
