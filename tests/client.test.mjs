import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = path => readFileSync(new URL('../client/' + path, import.meta.url), 'utf8')
const main = read('src/main.jsx')
const app = read('src/App.jsx')

test('the authenticated router retains home, session and dashboards', () => {
  assert.match(app, /<AuthProvider>\s*<Router>/)
  for (const path of ['/', '/chat/:sessionId', '/dashboards']) {
    assert.ok(app.includes('path="' + path + '"'))
  }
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
