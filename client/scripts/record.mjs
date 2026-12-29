// Record real answers of the demo for the home page. Run from client/: node scripts/record.mjs http://localhost:8000
// Add labels to record only those again, for example after the app has changed: ... 'An unclear question'
import { readFileSync, writeFileSync } from 'node:fs'
import { ask } from '../src/lib/events.js'

const base = process.argv[2] ?? 'http://localhost:8000'
const only = process.argv.slice(3)
const file = new URL('../src/lib/recording.json', import.meta.url)
const wanted = [
  { label: 'Contract against invoices', question: 'Which invoices were billed above the contract rate?' },
  { label: 'Spend over the year', question: 'How does monthly spend change over the year?' },
  { label: 'A contract term', question: 'How much notice do we have to give Brightwater Chemicals?' },
  { label: 'An unclear question', question: 'Which supplier is the best?', replies: ['The lowest total spend', 'The fewest invoices paid late'] },
  { label: 'Something not in the files', question: 'How many employees does Harrow Lane Manufacturing have?' },
]

const pause = ms => new Promise(done => setTimeout(done, ms))

class Unavailable extends Error {}

async function hear(question, thread) {
  await pause(11000) // The demo allows 6 questions a minute.
  const events = []
  const started = performance.now()
  await ask(question, thread, event => events.push(event), undefined, { path: `${base}/api/ask` })
  const last = events.at(-1)
  if (last.type !== 'done' || last.mode !== 'model') throw new Unavailable(`${question}: ${JSON.stringify(last)}`)
  return { question, seconds: Math.round((performance.now() - started) / 1000), events: events.filter(e => e.type !== 'recipe') }
}

const { tables, documents, definitions } = await (await fetch(`${base}/api/demo`)).json()
const kept = only.length ? JSON.parse(readFileSync(file, 'utf8')).examples : []
const examples = []
async function record({ label, question, replies = [] }) {
  const thread = crypto.randomUUID()
  const example = { label, ...await hear(question, thread) }
  if (!replies.length) return example
  if (example.events.at(-1).status !== 'needs_input') throw new Error(`${question} was not asked back`)
  example.replies = [await hear(replies[0], thread)]
  for (const reply of replies.slice(1)) {
    const again = crypto.randomUUID()
    await hear(question, again)
    example.replies.push(await hear(reply, again))
  }
  return example
}

for (const each of wanted) {
  if (only.length && !only.includes(each.label)) {
    examples.push(kept.find(example => example.label === each.label))
    continue
  }
  // Only a provider that does not answer is asked again. An answer is kept as it is, good or bad.
  for (let tries = 1; ; tries++) {
    try {
      const example = await record(each)
      examples.push(example)
      const said = [example, ...example.replies ?? []].map(turn => turn.events.filter(e => e.type === 'token').map(e => e.text).join('').slice(0, 200))
      console.log(example.seconds, 's', each.question, '→', said.join('\n   → '))
      break
    } catch (error) {
      if (!(error instanceof Unavailable) || tries === 12) throw error
      console.log('waiting for the provider:', error.message.slice(0, 160))
      await pause(90000)
    }
  }
}
const on = new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
writeFileSync(file, JSON.stringify({ on, data: { tables, documents, definitions }, examples }) + '\n')
