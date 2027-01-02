import assert from 'node:assert/strict'
import test from 'node:test'
import { huntOf } from '../src/lib/stocks.js'

const groups = [{ title: 'Last trading day', questions: ['Which 10 stocks gained the most?'] }]

test('the stock page says how far the prices go back', () => {
  const found = huntOf({ table: 'equity_daily', first: '2026-11-20', last: '2026-12-31', groups })
  assert.match(found.about, /^Daily prices from 20 November 2026 to 31 December 2026\. For study, not investment advice\.$/)
  assert.match(huntOf({ table: 'p', first: '2026-12-31', last: '2026-12-31', adjusted: 'adj_close', groups }).about, /December 2026, adjusted for splits and bonuses with “adj_close”\. For/)
  assert.match(huntOf({ table: 'p', first: '2026-12-31', last: '2026-12-31', adjusted: null, groups }).about, /December 2026, not adjusted for splits and bonuses\. For/)
  assert.equal(found.first, 'equity_daily')
  assert.equal(found.groups, groups)
  assert.match(huntOf({ table: 'p', first: '2026-12-31', last: '2026-12-31', groups }).about, /^Daily prices of 31 December 2026\./)
  assert.match(huntOf({ table: 'p', first: null, last: null, groups }).about, /^Daily prices from your table\./)
})

test('without prices the stock page says what is missing', () => {
  const none = huntOf({ table: null, groups: [] })
  assert.match(none.about, /Connect a database/)
  assert.equal(none.first, undefined)
  assert.match(huntOf({ table: null, unfit: true, groups: [] }).about, /hourly prices.*two exchanges/)
  assert.match(huntOf({ table: 'p', groups: [] }).about, /no prices yet/)
  assert.match(huntOf({ table: 'p', problem: 'The database took too long.', groups }).about, /could not be read\. The database took too long\./)
})

test('shared prices never ask the reader to connect something', () => {
  assert.match(huntOf({ table: null, groups: [] }, true).about, /no share prices here/)
  assert.match(huntOf({ table: null, unfit: true, groups: [] }, true).about, /no share prices here/)
  assert.equal(huntOf({ table: 'p', problem: 'Try again.', groups }, true).about, 'Try again.')
  assert.match(huntOf({ table: 'p', first: '2026-12-31', last: '2026-12-31', groups }, true).about, /^Daily prices of 31 December 2026\./)
})
