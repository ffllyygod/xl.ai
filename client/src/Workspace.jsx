import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowUp, Check, Square, TriangleAlert } from 'lucide-react'
import Brand from './Brand'
import Sheet from './Sheet'
import { ask } from './lib/events'
import { address, citedPages, linkCells, splitCitations } from './lib/cells'
import './workspace.css'

function apply(turn, event) {
  switch (event.type) {
    case 'step': return { ...turn, step: event.label }
    case 'sql': return { ...turn, sql: event.sql }
    case 'rows': return { ...turn, result: event }
    case 'token': return { ...turn, text: turn.text + event.text }
    case 'passages': return { ...turn, pages: event.passages }
    case 'restart': return { ...turn, text: '' }
    case 'checked': return { ...turn, problems: event.problems }
    case 'note': return { ...turn, note: event.text }
    case 'done': return { ...turn, running: false, outcome: event.status, mode: event.mode }
    case 'error': return { ...turn, running: false, error: event.message }
    default: return turn
  }
}

function Line({ text, turn, onMark, onPage }) {
  return splitCitations(text, turn.pages).map((part, i) => part.page ?
    <button key={i} className="cite" title={`${part.page.document}, page ${part.page.page}`}
      aria-label={`Source: ${part.page.document}, page ${part.page.page}`} onClick={() => onPage(turn.id, part.page)}>{part.page.number}</button> :
    <Cells key={i} text={part} turn={turn} onMark={onMark}/>)
}

function Cells({ text, turn, onMark }) {
  return linkCells(text, turn.result).map((part, i) => typeof part === 'string' ? part :
    <button key={i} className="cell" title={`Cell ${address(part.row, part.column)}`}
      aria-label={`${part.text}, cell ${address(part.row, part.column)}`}
      onMouseEnter={() => onMark(turn.id, part)} onFocus={() => onMark(turn.id, part)} onClick={() => onMark(turn.id, part)}>{part.text}</button>)
}

function Checked({ problems }) {
  return problems.length ? <p className="checked doubt"><TriangleAlert size={17} aria-hidden="true"/>Check this answer yourself. {problems.join(' ')}</p> :
    <p className="checked"><Check size={17} aria-hidden="true"/>Every figure was found in the rows or pages.</p>
}

function Answer({ turn, onMark, onPage }) {
  const sources = citedPages(turn.text, turn.pages)
  const lines = turn.text.split('\n').filter(line => line.trim())
  return <div className="answer">
    {lines.map((line, i) => <p key={i} className={/^[-•] /.test(line) ? 'item' : ''}>
      <Line text={line.replace(/^[-•] /, '')} turn={turn} onMark={onMark} onPage={onPage}/>
    </p>)}
    {!turn.running && sources.length > 0 && <ul className="sources">{sources.map(page => <li key={page.number}>
      <button onClick={() => onPage(turn.id, page)}><span>{page.number}</span>{page.document}, page {page.page}</button></li>)}</ul>}
    {turn.problems && <Checked problems={turn.problems}/>}
    {turn.mode === 'exact' && <p className="aside">The language model is unavailable, so this was calculated directly. {turn.note}</p>}
  </div>
}

export default function Workspace() {
  const [demo, setDemo] = useState(null)
  const [failed, setFailed] = useState(false)
  const [turns, setTurns] = useState([])
  const [view, setView] = useState({ turn: null, tab: 'result', marked: null, page: null })
  const [question, setQuestion] = useState('')
  const running = useRef(null)
  const count = useRef(0)
  const end = useRef(null)
  const input = useRef(null)
  const thread = useRef(crypto.randomUUID())
  const location = useLocation()
  const navigate = useNavigate()
  const busy = turns.at(-1)?.running
  const waiting = turns.at(-1)?.outcome === 'needs_input'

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
    let written = { text: '' }
    setTurns(all => [...all, { id, question: text.trim(), text: '', running: true, step: 'Sending the question' }])
    try {
      await ask(text.trim(), thread.current, event => {
        update(event)
        written = apply(written, event)
        if (event.type === 'rows') setView({ turn: id, tab: 'result', marked: null, page: null })
        // Without rows the page is the evidence, so open the first one that is cited.
        if (event.type === 'done' && !written.result) {
          const [page] = citedPages(written.text, written.pages)
          if (page) setView({ turn: id, tab: page.document, marked: null, page })
        }
        if (event.type === 'done' && event.status === 'needs_input') input.current?.focus()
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

  const restart = () => {
    running.current?.abort()
    thread.current = crypto.randomUUID()
    setTurns([])
    setView({ turn: null, tab: demo.tables[0].name, marked: null, page: null })
    input.current?.focus()
  }
  const mark = (turn, { row, column }) => setView({ turn, tab: 'result', marked: { row, column }, page: null })
  const openPage = (turn, page) => setView({ turn, tab: page.document, marked: null, page })
  const shown = turns.find(t => t.id === view.turn)

  return <div className="desk">
    <header><Brand href="/"/><p>Demo with invented companies and figures</p>
      {turns.length > 0 && <button className="fresh" onClick={restart}>New conversation</button>}</header>
    <main>
      <section className="talk" aria-label="Conversation">
        <div className="log" tabIndex={0} role="region" aria-label="Questions and answers">
          {!turns.length && <div className="start">
            <h1>Ask about these invoices and contracts</h1>
            <p>Every answer comes with the rows and pages behind it.</p>
            {failed && <p role="alert">The workspace could not be loaded. Refresh the page to try again.</p>}
            <ul>{demo?.questions.map(q => <li key={q}><button onClick={() => send(q)}>{q}</button></li>)}</ul>
          </div>}
          {turns.map(turn => <article key={turn.id} className={shown?.id === turn.id ? 'current' : ''}>
            <h2>{turn.question}</h2>
            {turn.text && <Answer turn={turn} onMark={mark} onPage={openPage}/>}
            {turn.running && !turn.text && <p className="step">{turn.step}…</p>}
            {turn.error && <p className="problem">{turn.error} {turn === turns.at(-1) && <button onClick={() => send(turn.question)}>Ask again</button>}</p>}
            {turn.result && shown?.id !== turn.id && <button className="reopen" onClick={() => setView({ turn: turn.id, tab: 'result', marked: null, page: null })}>Show its rows</button>}
          </article>)}
          <div ref={end}/>
        </div>
        <p className="spoken" aria-live="polite">{busy ? turns.at(-1).step : turns.length ? turns.at(-1).error ?? 'Answer ready' : ''}</p>
        <form onSubmit={e => { e.preventDefault(); send(question) }}>
          <input ref={input} aria-label={waiting ? 'Your reply' : 'Question'} placeholder={waiting ? 'Type your reply' : turns.length ? 'Ask a follow-up' : 'Ask a question'} value={question} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          {busy ? <button type="button" aria-label="Stop" onClick={() => running.current?.abort()}><Square size={15} fill="currentColor"/></button> :
            <button aria-label="Ask" disabled={question.trim().length < 2}><ArrowUp size={20}/></button>}
        </form>
      </section>
      {demo && <Sheet tables={demo.tables} documents={demo.documents ?? []} turn={shown} tab={view.tab} marked={view.marked} page={view.page}
        onTab={tab => setView(v => ({ ...v, tab, marked: null, page: null }))}/>}
    </main>
  </div>
}
