import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowUp, Square } from 'lucide-react'
import Brand from './Brand'
import Sheet from './Sheet'
import { ask } from './lib/events'
import { address, linkCells } from './lib/cells'
import './workspace.css'

function apply(turn, event) {
  switch (event.type) {
    case 'step': return { ...turn, step: event.label }
    case 'sql': return { ...turn, sql: event.sql }
    case 'rows': return { ...turn, result: event }
    case 'token': return { ...turn, text: turn.text + event.text }
    case 'note': return { ...turn, note: event.text }
    case 'done': return { ...turn, running: false, outcome: event.status, mode: event.mode }
    case 'error': return { ...turn, running: false, error: event.message }
    default: return turn
  }
}

function Line({ text, turn, onMark }) {
  return linkCells(text, turn.result).map((part, i) => typeof part === 'string' ? part :
    <button key={i} className="cell" title={`Cell ${address(part.row, part.column)}`}
      aria-label={`${part.text}, cell ${address(part.row, part.column)}`}
      onMouseEnter={() => onMark(turn.id, part)} onFocus={() => onMark(turn.id, part)} onClick={() => onMark(turn.id, part)}>{part.text}</button>)
}

function Answer({ turn, onMark }) {
  const lines = turn.text.split('\n').filter(line => line.trim())
  return <div className="answer">
    {lines.map((line, i) => <p key={i} className={/^[-•] /.test(line) ? 'item' : ''}>
      <Line text={line.replace(/^[-•] /, '')} turn={turn} onMark={onMark}/>
    </p>)}
    {turn.mode === 'exact' && <p className="aside">The language model is unavailable, so this was calculated directly. {turn.note}</p>}
  </div>
}

export default function Workspace() {
  const [demo, setDemo] = useState(null)
  const [failed, setFailed] = useState(false)
  const [turns, setTurns] = useState([])
  const [view, setView] = useState({ turn: null, tab: 'result', marked: null })
  const [question, setQuestion] = useState('')
  const running = useRef(null)
  const count = useRef(0)
  const end = useRef(null)
  const location = useLocation()
  const navigate = useNavigate()
  const busy = turns.at(-1)?.running

  useEffect(() => {
    fetch('/api/demo').then(r => r.ok ? r.json() : Promise.reject(r)).then(data => {
      setDemo(data)
      setView(v => v.turn ? v : { ...v, tab: data.tables[0].name })
    }).catch(() => setFailed(true))
  }, [])

  const send = useCallback(async text => {
    if (running.current || text.trim().length < 2) return
    const controller = running.current = new AbortController()
    const id = ++count.current
    const update = event => setTurns(all => all.map(t => t.id === id ? apply(t, event) : t))
    setQuestion('')
    setTurns(all => [...all, { id, question: text.trim(), text: '', running: true, step: 'Sending the question' }])
    try {
      await ask(text.trim(), event => {
        update(event)
        if (event.type === 'rows') setView({ turn: id, tab: 'result', marked: null })
      }, controller.signal)
    } catch (error) {
      update({ type: 'error', message: controller.signal.aborted ? 'Stopped.' : error.message })
    } finally {
      running.current = null
    }
  }, [])

  // A question typed on the home page arrives with the navigation and is asked once.
  useEffect(() => {
    const first = location.state?.question
    if (!first) return
    navigate('.', { replace: true, state: null })
    send(first)
  }, [location.state, navigate, send])

  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [turns])

  const mark = (turn, { row, column }) => setView({ turn, tab: 'result', marked: { row, column } })
  const shown = turns.find(t => t.id === view.turn)

  return <div className="desk">
    <header><Brand href="/"/><p>Demo workspace. All companies and figures are invented.</p></header>
    <main>
      <section className="talk" aria-label="Conversation">
        <div className="log" tabIndex={0} role="region" aria-label="Questions and answers">
          {!turns.length && <div className="start">
            <h1>Ask about these invoices</h1>
            <p>Every answer comes with the query and rows behind it.</p>
            {failed && <p role="alert">The workspace could not be loaded. Refresh the page to try again.</p>}
            <ul>{demo?.questions.map(q => <li key={q}><button onClick={() => send(q)}>{q}</button></li>)}</ul>
          </div>}
          {turns.map(turn => <article key={turn.id} className={shown?.id === turn.id ? 'current' : ''}>
            <h2>{turn.question}</h2>
            {turn.text && <Answer turn={turn} onMark={mark}/>}
            {turn.running && !turn.text && <p className="step">{turn.step}…</p>}
            {turn.error && <p className="problem">{turn.error}</p>}
            {turn.result && shown?.id !== turn.id && <button className="reopen" onClick={() => setView({ turn: turn.id, tab: 'result', marked: null })}>Show its rows</button>}
          </article>)}
          <div ref={end}/>
        </div>
        <p className="spoken" aria-live="polite">{busy ? turns.at(-1).step : turns.length ? turns.at(-1).error ?? 'Answer ready' : ''}</p>
        <form onSubmit={e => { e.preventDefault(); send(question) }}>
          <input aria-label="Question" placeholder="Ask a question" value={question} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          {busy ? <button type="button" aria-label="Stop" onClick={() => running.current?.abort()}><Square size={15} fill="currentColor"/></button> :
            <button aria-label="Ask" disabled={question.trim().length < 2}><ArrowUp size={20}/></button>}
        </form>
      </section>
      {demo && <Sheet tables={demo.tables} turn={shown} tab={view.tab} marked={view.marked}
        onTab={tab => setView(v => ({ ...v, tab, marked: null }))}/>}
    </main>
  </div>
}
