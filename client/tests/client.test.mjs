import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8')
const main = read('src/main.jsx')

test('Vite entry matches the React mount', () => {
  const html = read('index.html')
  assert.ok(html.includes('id="root"'))
  assert.ok(html.includes('type="module" src="/src/main.jsx"'))
  assert.ok(main.includes('getElementById("root")'))
})

test('the product is named xl.ai', () => {
  assert.match(read('index.html'), /<title>xl\.ai<\/title>/)
  assert.match(read('src/Brand.jsx'), /<\/svg>xl\.ai<\/a>/)
})
