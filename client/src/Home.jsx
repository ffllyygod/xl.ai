import { lazy, Suspense, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowUp, Plus } from 'lucide-react'
import Brand from './Brand'
import Invoices from './home/Invoices'
import Measured from './home/Measured'
import Months from './home/Months'
import Opening from './home/Opening'
import TryCheck from './home/TryCheck'
import Safely from './home/Safely'
import { useSeen } from './home/useSeen'
import Words from './home/Words'
import './home.css'

// The recorded answers are large, so they load when the visitor comes near them.
const Player = lazy(async () => {
  const [{ default: Shown }, { default: recording }] = await Promise.all([import('./home/Player'), import('./lib/recording.json')])
  return { default: () => <Shown recording={recording}/> }
})

const faq = [
  ['Can I use my own files?', 'Yes, in your own workspace after signing in. This is a trial, so add only invented or public files: parts of them are sent to a language model through Vercel, using only providers that agree not to keep the text or train on it. Removing a file deletes everything that was read from it.'],
  ['Who does the arithmetic?', 'The database. A language model writes a read-only query, the database runs it over every row, and the model describes the result.'],
  ['What does the language model receive?', 'Column names, short category lists, up to 50 result rows and the pages that were found. Every answer has a tab that shows the exact text.'],
  ['What data is in the demo?', 'Invented supplier invoices for 2026, six invented contracts and a purchasing policy. No real company, person or price appears in them.'],
]

function Close() {
  const [question, setQuestion] = useState('')
  const navigate = useNavigate()
  const open = event => {
    event.preventDefault()
    navigate('/demo', { state: question.trim().length > 1 ? { question: question.trim() } : null })
  }
  return <section className="close" id="questions">
    <div>
      <h2>Ask the invoices something yourself</h2>
      <form onSubmit={open}>
        <input aria-label="Your question about the sample files" placeholder="Which invoices are not paid yet?" value={question} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
        <button aria-label="Ask in the demo"><ArrowUp size={22}/></button>
      </form>
      <p>The demo needs no account. <Link to="/workspace">Sign in to use your own files</Link></p>
    </div>
    <div className="faq">{faq.map(([q, a]) => <details key={q}><summary>{q}<Plus size={20} aria-hidden="true"/></summary><p>{a}</p></details>)}</div>
  </section>
}

export default function Home() {
  const [examples, near] = useSeen(0, '500px')
  return <main id="top" className="site">
    <Opening/>
    <section className="examples" id="examples" ref={examples}>
      <h2>Pick a question and look behind the answer</h2>
      <div className="room">{near && <Safely fallback={<p className="caption">The recorded answers could not be loaded. <Link to="/demo">Open the demo</Link> to ask the questions there.</p>}>
        <Suspense fallback={null}><Player/></Suspense></Safely>}</div>
    </section>
    <section className="check" id="check">
      <div><h2>Change a figure and the check notices</h2>
        <p>Every answer is compared with its rows and pages before you see it. This finds invented figures. It cannot tell whether your question was understood, so the query is always there to read.</p></div>
      <TryCheck/>
    </section>
    <section className="dark">
      <h2>Seven overcharges are hard to see in 132 rows</h2>
      <Invoices/>
    </section>
    <section className="own">
      <h2>You decide what “large” means</h2>
      <Words/>
    </section>
    <section className="again-monthly">
      <div><h2>Next month, run the same report again</h2>
        <p>A saved report keeps the query and reads the new file.</p></div>
      <Months/>
    </section>
    <section className="proof" id="measured">
      <h2>How often it is right</h2>
      <Measured/>
    </section>
    <Close/>
    <footer><Brand href="#top"/><p>The examples use invented data only.</p><Link className="how" to="/system">How it works inside</Link><Link className="solid" to="/demo">Open the demo</Link></footer>
  </main>
}
