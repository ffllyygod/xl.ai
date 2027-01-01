import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Brand from './Brand'
import { money, seconds, whole, WORKER } from './lib/trace'
import './system.css'

const STEPS = [
  ['plan', 'Plan', 'Reads the question, the column names and the document names. Decides whether to search, write a query, or ask back.'],
  ['search', 'Search', 'Finds the pages that matter, if the question needs a document. The plan continues with those pages.'],
  ['query', 'Calculate', 'Accepts one read-only query, checks every value copied from a page, then runs it over all rows.'],
  ['answer', 'Write', 'Describes the result in a few sentences, from at most 50 rows and the pages used.'],
  ['verify', 'Check', 'Looks up every figure and page number of the answer. One that is not found sends the answer back once.'],
]

const FAILURES = [
  ['The model says nothing', 'Each call has its own deadline. A second attempt follows, then you get the rows without a summary.'],
  ['The provider is down', 'Questions asked before are answered from checked, saved answers. Simple totals are calculated directly.'],
  ['The query is wrong', 'The error goes back to the model, at most twice. After that it says that it could not work it out.'],
  ['A figure is in no source', 'The answer is corrected once. If the figure still cannot be found, the answer carries a warning.'],
  ['A server stops halfway', 'Conversations are kept in Postgres. Your reply to a question can continue on any other server.'],
]

const ENOUGH = 5 // Fewer answers say nothing about typical times.

function Numbers({ stats }) {
  const facts = [
    [seconds(stats.half), 'typical time to a finished, checked answer'],
    [seconds(stats.first_word), 'until the first words appear'],
    [seconds(stats.most), 'or less for 95 of 100 answers'],
    stats.input !== null && [whole(stats.input + stats.output), 'tokens per answer, on average'],
    stats.cost != null && [money(stats.cost), 'paid to the model for an answer, on average'],
    [`${Math.round(stats.saved / stats.questions * 100)}%`, 'of questions answered from saved, checked answers'],
  ].filter(Boolean)
  return <dl className="facts">{facts.map(([value, name]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
}

export default function System() {
  const [stats, setStats] = useState(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    document.title = 'How xl.ai works'
    fetch('/api/demo/stats').then(r => r.ok ? r.json() : Promise.reject(r)).then(setStats).catch(() => setFailed(true))
    return () => { document.title = 'xl.ai' }
  }, [])
  const measured = stats?.made >= ENOUGH
  const longest = measured ? Math.max(...STEPS.map(([id]) => stats.steps[id]?.seconds ?? 0)) : 0
  return <main className="system">
    <header><Brand href="/"/><Link to="/demo">Open the demo</Link></header>
    <section>
      <h1>The model writes. The database counts. Code checks.</h1>
      <p className="intro">What happens between your question and the answer, with times measured in the public demo.</p>
      <ol className="flow">{STEPS.map(([id, name, text]) => <li key={id} className={WORKER[id] === 'Model' ? 'model' : ''}>
        <h2>{name}</h2><p className="who">{WORKER[id]}</p><p>{text}</p>
        {measured && stats.steps[id] && <div className="time"><i style={{ width: `${Math.max(2, stats.steps[id].seconds / longest * 100)}%` }}/><b>{seconds(stats.steps[id].seconds)}</b></div>}
      </li>)}</ol>
    </section>
    <section className="live" aria-live="polite">
      <h2>{measured ? 'Measured in the last 7 days' : 'Live numbers'}</h2>
      {measured ? <><Numbers stats={stats}/>
        <p className="base">From {whole(stats.questions)} finished demo questions. Times count the {whole(stats.made)} answers made by the model.
          {stats.without_model > 0 && ` ${whole(stats.without_model)} more ended without a full answer, because the model did not respond or no query worked.`}</p></> :
        <p className="base">{failed ? 'The numbers could not be loaded. Refresh the page to try again.' : stats ? `The model made ${stats.made || 'no'} ${stats.made === 1 ? 'answer' : 'answers'} in the last 7 days, too few for typical times. Ask something in the demo to add one.` : 'Loading the numbers…'}</p>}
    </section>
    <section>
      <h2>When something goes wrong</h2>
      <dl className="failures">{FAILURES.map(([what, then]) => <div key={what}><dt>{what}</dt><dd>{then}</dd></div>)}</dl>
      <p className="more"><a href="https://github.com/ffllyygod/xl.ai/blob/main/docs/SYSTEM-DESIGN.md">Read the system design</a><a href="https://github.com/ffllyygod/xl.ai/blob/main/docs/EVALS.md">See how often it is right</a></p>
    </section>
  </main>
}
