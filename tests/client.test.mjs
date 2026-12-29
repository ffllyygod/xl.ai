import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = path => readFileSync(new URL('../client/' + path, import.meta.url), 'utf8')
const main = read('src/main.jsx')
const app = read('src/App.jsx')

test('the auth provider wraps the router', () => {
  assert.match(app, /<AuthProvider>\s*<Router>/)
})

test('Vite entry matches the React mount', () => {
  const html = read('index.html')
  assert.ok(html.includes('id="root"'))
  assert.ok(html.includes('type="module" src="/src/main.jsx"'))
  assert.ok(main.includes('getElementById("root")'))
})

test('only one auth provider owns startup', () => {
  assert.equal((main + app).match(/<AuthProvider>/g)?.length, 1)
})

test('the product is named xl.ai', () => {
  const home = read('src/Home.jsx')
  assert.match(read('index.html'), /<title>xl\.ai<\/title>/)
  assert.match(home, /<\/svg>xl\.ai<\/a>/)
})
