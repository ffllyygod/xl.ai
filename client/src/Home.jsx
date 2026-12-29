import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowUp, ArrowUpRight, ArrowDown, Plus } from 'lucide-react'
import Brand from './Brand'
import Terrain from './Terrain'
import './home.css'

const examples = ['Which suppliers did we spend the most with?', 'Which invoices were paid more than 10 days late?']
const faq = [
  ['What data is in the demo?', 'A set of invented supplier invoices for 2026. No real company, person or price appears in it.'],
  ['How does it calculate?', 'A language model writes a read-only SQL query. The database then computes the result over every row, and the model describes it.'],
  ['How can I check an answer?', 'The rows and the query sit next to each answer. Point at an underlined figure to see the cell it came from.'],
  ['Can I use my own files?', 'Not yet. Uploads arrive together with accounts, so that your files stay in your own workspace.'],
]

export default function Home() {
  const [question, setQuestion] = useState('')
  const navigate = useNavigate()
  const open = text => navigate('/demo', { state: text.trim().length > 1 ? { question: text.trim() } : null })

  return <main id="top" className="site">
    <section className="sky">
      <Terrain/>
      <header>
        <Brand href="#top"/>
        <nav><a href="#workflow">How it works</a><a href="#faq">FAQ</a></nav>
        <Link className="pill" to="/demo">Open demo <ArrowUpRight size={16}/></Link>
      </header>
      <div className="intro">
        <h1>Talk to your <em>data.</em></h1>
        <p>Ask in plain language and see the rows behind every answer.</p>
        <form className="composer" onSubmit={e => { e.preventDefault(); open(question) }}>
          <input aria-label="Question about the sample invoices" placeholder="Ask about the sample invoices" value={question} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          <div className="tools">
            {examples.map(text => <button key={text} type="button" onClick={() => open(text)}><span>{text}</span></button>)}
            <button type="submit" className="send" aria-label="Ask question"><ArrowUp size={22}/></button>
          </div>
        </form>
      </div>
      <a className="down" href="#workflow" aria-label="See how it works"><ArrowDown size={20}/></a>
    </section>
    <section className="below" id="workflow">
      <h2>From question to <em>finding.</em></h2>
      <div className="steps">
        <div><h3>Ask</h3><p>Type the question the way you would put it to a colleague. No column names needed.</p></div>
        <div><h3>Compute</h3><p>The question becomes one read-only query, checked before it runs over every row.</p></div>
        <div><h3>Check</h3><p>Each answer keeps its query and rows. Figures point to the cell they came from.</p></div>
      </div>
      <Link className="pill" to="/demo">Open demo <ArrowUpRight size={16}/></Link>
    </section>
    <section className="below" id="faq"><h2>Questions</h2>{faq.map(([q, a]) => <details key={q}><summary>{q}<Plus size={19}/></summary><p>{a}</p></details>)}</section>
    <footer><Brand href="#top"/><a href="#top">Back to top</a></footer>
  </main>
}
