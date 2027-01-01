import assert from 'node:assert/strict'
import test from 'node:test'
import { huntOf } from '../src/lib/stocks.js'

const groups = [{ title: 'Last trading day', questions: ['Which 10 stocks gained the most?'] }]

test('the stock page says how far the prices go back', () => {
  const found = huntOf({ table: 'equity_daily', first: '2026-11-20', last: '2026-12-31', days: 30, groups })
  assert.match(found.about, /^30 trading days of prices, from 20 November 2026 to 31 December 2026\./)
  assert.match(found.about, /not investment advice/)
  assert.equal(found.first, 'equity_daily')
  assert.equal(found.groups, groups)
  assert.match(huntOf({ table: 'p', first: '2026-12-31', last: '2026-12-31', days: 1, groups }).about, /^1 trading day of prices, 31 December 2026\./)
  assert.match(huntOf({ table: 'p', first: '2023-01-02', last: '2026-12-31', days: 1044, groups }).about, /^1,044 trading days/)
})

test('without prices the stock page says what is missing', () => {
  const none = huntOf({ table: null, groups: [] })
  assert.match(none.about, /Connect a database/)
  assert.equal(none.first, undefined)
  assert.match(huntOf({ table: 'p', days: 0, groups: [] }).about, /no prices yet/)
  assert.match(huntOf({ table: 'p', problem: 'The database took too long.', groups }).about, /could not be read\. The database took too long\./)
})
