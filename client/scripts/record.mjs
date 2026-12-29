// Record real answers of the demo for the home page. Run from client/: node scripts/record.mjs http://localhost:8000
import { writeFileSync } from 'node:fs'
import { ask } from '../src/lib/events.js'

const base = process.argv[2] ?? 'http://localhost:8000'
const wanted = [
  { label: 'Contract against invoices', question: 'Which invoices were billed above the contract rate?' },
  { label: 'Spend over the year', question: 'How does monthly spend change over the year?' },
  { label: 'A contract term', question: 'How much notice do we have to give Brightwater Chemicals?' },
  { label: 'An unclear question', question: 'Which supplier is the best?', replies: ['The lowest total spend', 'The fewest invoices paid late'] },
  { label: 'Something not in the files', question: 'How many employees does Harrow Lane Manufacturing have?' },
]

async function hear(question, thread) {
  const events = []
  const started = performance.now()
  await ask(question, thread, event => events.push(event), undefined, { path: `${base}/api/ask` })
  const last = events.at(-1)
  if (last.type !== 'done' || last.mode !== 'model') throw new Error(`${question}: ${JSON.stringify(last)}`)
  return { question, seconds: Math.round((performance.now() - started) / 1000), events: events.filter(e => e.type !== 'recipe') }
}

const { tables, documents, definitions } = await (await fetch(`${base}/api/demo`)).json()
const examples = []
for (const { label, question, replies } of wanted) {
  const thread = crypto.randomUUID()
  const example = { label, ...await hear(question, thread) }
  if (replies) {
    if (example.events.at(-1).status !== 'needs_input') throw new Error(`${question} was not asked back`)
    example.replies = [await hear(replies[0], thread)]
    for (const reply of replies.slice(1)) {
      const again = crypto.randomUUID()
      await hear(question, again)
      example.replies.push(await hear(reply, again))
    }
  }
  examples.push(example)
  console.log(example.seconds, 's', question, '→', example.events.filter(e => e.type === 'token').map(e => e.text).join('').slice(0, 140))
}
const on = new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
writeFileSync(new URL('../src/lib/recording.json', import.meta.url), JSON.stringify({ on, data: { tables, documents, definitions }, examples }) + '\n')
