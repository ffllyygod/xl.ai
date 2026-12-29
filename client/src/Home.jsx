import { Component, lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowUp, Plus } from 'lucide-react'
import Brand from './Brand'
import invoices from './lib/invoices.json'
import { euro, totals, views } from './lib/field'
import './home.css'

const Field = lazy(() => import('./Field'))

const over = invoices.filter(views.over.found)
const late = invoices.filter(views.late.found)
const ranking = totals(invoices)
const spent = ranking.reduce((sum, s) => sum + s.total, 0)
const overpaid = over.reduce((sum, i) => sum + Number(i.over), 0)

const questions = [
  { view: 'over', label: 'Billed above contract?', full: 'Which invoices were billed above the contract rate?',
    finding: <><strong>{over.length} of {invoices.length} invoices</strong> were billed above contract, EUR {euro(overpaid)} too much.</> },
  { view: 'late', label: 'Paid late?', full: 'Which invoices were paid more than 10 days late?',
    finding: <><strong>{late.length} of {invoices.length} invoices</strong> were paid more than 10 days late.</> },
  { view: 'spend', label: 'Biggest supplier?', full: 'Which suppliers did we spend the most with?',
    finding: <><strong>{ranking[0].supplier}</strong> received EUR {euro(ranking[0].total)}, {(ranking[0].total / spent * 100).toFixed(0)}% of all spend.</> },
]

const faq = [
  ['What data is in the demo?', 'Invented supplier invoices for 2026, six invented contracts and a purchasing policy. No real company, person or price appears in them.'],
  ['Who does the arithmetic?', 'The database. A language model writes a read-only query, the database runs it over every row, and the model describes the result.'],
  ['What if the answer contains a wrong figure?', 'Each figure is compared with the rows and pages behind it. If one is missing there, the answer is corrected once. If it is still missing, you see a warning that names the figure. This does not prove that the query itself was the right one, so the query is always shown.'],
  ['Can I use my own files?', 'Yes, in your own workspace after signing in. This is a trial, so add only invented or public files: parts of them are sent to a language model hosted by NVIDIA, which may use them to improve its products. Removing a file deletes everything that was read from it.'],
]

function describe(i) {
  if (Number(i.over) > 0) return `Billed ${euro(i.price)}, contract ${euro(i.rate)}`
  return i.late > 0 ? `EUR ${euro(i.total)}, paid ${i.late} ${i.late === 1 ? 'day' : 'days'} late` : `EUR ${euro(i.total)}`
}

// The same field without WebGL: one square per invoice.
function Flat({ view }) {
  const { found } = views[view]
  return <div className="flat" aria-hidden="true">{invoices.map(i => <i key={i.id} className={found(i, ranking[0].supplier) ? 'found' : ''}/>)}</div>
}

class Safely extends Component {
  state = { broken: false }
  static getDerivedStateFromError() { return { broken: true } }
  render() { return this.state.broken ? this.props.fallback : this.props.children }
}

function supports3d() {
  try { return Boolean(document.createElement('canvas').getContext('webgl2')) } catch { return false }
}

function usePortrait() {
  const [portrait, setPortrait] = useState(() => matchMedia('(max-width: 700px)').matches)
  useEffect(() => {
    const query = matchMedia('(max-width: 700px)')
    const change = () => setPortrait(query.matches)
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  return portrait
}

function Proof() {
  const [source, setSource] = useState('page')
  const figure = (id, text) => <button aria-pressed={source === id} onPointerEnter={() => setSource(id)} onFocus={() => setSource(id)} onClick={() => setSource(id)}>{text}</button>
  return <section className="proof" id="proof">
    <p className="claim">INV-0077 was billed at {figure('cell', 'EUR 251.28')} per drum. The contract says {figure('page', 'EUR 218.50')}.</p>
    <div className={`sources ${source}`}>
      <figure>
        <figcaption>invoices.csv, cell G78</figcaption>
        <table>
          <thead><tr><td/><th scope="col">A</th><th scope="col">C</th><th scope="col">F</th><th scope="col">G</th></tr></thead>
          <tbody>
            <tr><th scope="row">1</th><td>invoice_id</td><td>item</td><td>quantity</td><td>unit_price_eur</td></tr>
            <tr><th scope="row">78</th><td>INV-0077</td><td>Solvent drum</td><td>66</td><td className="hit">251.28</td></tr>
          </tbody>
        </table>
      </figure>
      <figure>
        <figcaption>contract-brightwater.pdf, page 2</figcaption>
        <blockquote>
          <b>4. Contract prices</b>
          <p>The Supplier may not invoice a higher unit price without a signed amendment.</p>
          <p>Solvent drum: <span className="hit">EUR 218.50</span> per drum</p>
        </blockquote>
      </figure>
    </div>
  </section>
}

export default function Home() {
  const [chosen, setChosen] = useState(null)
  const [question, setQuestion] = useState('')
  const [pointed, setPointed] = useState(null)
  const [deep] = useState(supports3d)
  const label = useRef(null)
  const portrait = usePortrait()
  const navigate = useNavigate()
  const active = questions.find(q => q.view === chosen)
  const view = chosen ?? 'all'

  // The sheet stands complete for a moment, then answers the first question by itself.
  useEffect(() => {
    if (chosen) return
    const timer = setTimeout(() => setChosen('over'), 1900)
    return () => clearTimeout(timer)
  }, [chosen])

  const open = text => navigate('/demo', { state: text.trim().length > 1 ? { question: text.trim() } : null })
  const point = (index, event) => {
    setPointed(index)
    if (event && label.current) {
      const box = label.current.parentElement.getBoundingClientRect()
      const x = Math.min(Math.max(event.clientX - box.left, 120), box.width - 120)
      label.current.style.transform = `translate(${x}px, ${event.clientY - box.top}px)`
    }
  }
  const invoice = pointed === null ? null : invoices[pointed]

  return <main id="top" className="site">
    <section className="opening">
      <header>
        <Brand href="#top"/>
        <nav><a href="#proof">Sources</a><a href="#steps">How it works</a><a href="#faq">Questions</a></nav>
        <div className="doors"><Link to="/workspace">Sign in</Link><Link className="open" to="/demo">Open the demo</Link></div>
      </header>
      <div className="words">
        <h1>Ask across your spreadsheets and contracts</h1>
        <p>Every figure in the answer leads to the cell or page it came from.</p>
      </div>
      <div className="field">
        {deep ? <Safely fallback={<Flat view={view}/>}><Suspense fallback={null}>
          <Field invoices={invoices} view={view} portrait={portrait} pointed={pointed} onPoint={point}/>
        </Suspense></Safely> : <Flat view={view}/>}
        <div ref={label} className="label" hidden={!invoice} aria-hidden="true">
          {invoice && <p><strong>{invoice.id}</strong> {invoice.supplier}<br/>{describe(invoice)}</p>}
        </div>
      </div>
      <div className="ask">
        <p className="finding" aria-live="polite">{active ? active.finding : `${invoices.length} invoices, one block each. Taller means more expensive.`}</p>
        <div className="choices" role="group" aria-label="Questions to try on the invoices">
          {questions.map(q => <button key={q.view} aria-pressed={chosen === q.view}
            onClick={() => { setChosen(q.view); setQuestion(q.full) }}>{q.label}</button>)}
        </div>
        <form onSubmit={e => { e.preventDefault(); open(question || active?.full || '') }}>
          <input aria-label="Your question about the sample files" placeholder="Or type your own question" value={question} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          <button aria-label="Ask in the demo"><ArrowUp size={20}/></button>
        </form>
      </div>
    </section>

    <Proof/>

    <section className="steps" id="steps">
      <h2>What happens to a question</h2>
      <ol>
        <li><h3>It reads</h3><p>The contracts and policies are searched for the terms, rates and limits that matter.</p></li>
        <li><h3>It calculates</h3><p>One read-only query runs over every row. A rate copied from a contract is compared with the page before the query may run.</p></li>
        <li><h3>It checks</h3><p>Every figure and page number in the answer must exist in the sources. If the question is unclear, it asks you first.</p></li>
      </ol>
    </section>

    <section className="steps again">
      <h2>Made for questions that come back every month</h2>
      <ul>
        <li><h3>Your own words</h3><p>Write down once that net revenue means revenue minus refunds. Questions that use the term are answered that way, and the answer says so.</p></li>
        <li><h3>Saved reports</h3><p>A report keeps the query behind an answer. Replace the file with next month’s and run it again. The same query reads the new rows.</p></li>
        <li><h3>Whole workbooks</h3><p>An Excel file with one sheet per month is read as one table, so a question can span the year.</p></li>
        <li><h3>What was sent</h3><p>Each answer lists what the language model received, down to the exact text.</p></li>
      </ul>
    </section>

    <section className="faq" id="faq">
      <h2>Good to know</h2>
      <div>{faq.map(([q, a]) => <details key={q}><summary>{q}<Plus size={20} aria-hidden="true"/></summary><p>{a}</p></details>)}</div>
    </section>

    <footer><Brand href="#top"/><p>The demo uses invented data only.</p><Link className="open" to="/demo">Open the demo</Link></footer>
  </main>
}
