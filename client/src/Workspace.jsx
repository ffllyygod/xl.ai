import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowUp, Check, Square, TriangleAlert } from 'lucide-react'
import Brand from './Brand'
import Sheet from './Sheet'
import { ask } from './lib/events'
import { chartOf } from './lib/chart'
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
    case 'sent': return { ...turn, sent: [...turn.sent, event] }
    case 'definitions': return { ...turn, definitions: event.used }
    case 'recipe': return { ...turn, recipe: event }
    case 'done': return { ...turn, running: false, outcome: event.status, mode: event.mode }
    case 'error': return { ...turn, running: false, error: event.message }
    default: return turn
  }
}

const firstTab = data => data.tables[0]?.name ?? data.documents[0]?.name ?? ':files'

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

function Save({ turn, onSave, onOpen }) {
  const [title, setTitle] = useState(null)
  const [state, setState] = useState('')
  if (state === 'saved') return <p className="aside" role="status">Saved. <button onClick={onOpen}>Open reports</button></p>
  if (title === null) return <button className="reopen" onClick={() => setTitle(turn.question.slice(0, 120))}>Save as report</button>
  const save = async event => {
    event.preventDefault()
    setState('saving')
    try {
      await onSave(title.trim(), turn.recipe)
      setState('saved')
    } catch (error) {
      setState(error.message)
    }
  }
  return <form className="save" onSubmit={save}>
    <input autoFocus aria-label="Report title" value={title} maxLength={120} onChange={e => setTitle(e.target.value)} onKeyDown={e => e.key === 'Escape' && setTitle(null)}/>
    <button disabled={!title.trim() || state === 'saving'}>Save</button>
    {state && state !== 'saving' && <p role="alert">{state}</p>}
  </form>
}

function Answer({ turn, onMark, onPage, onTab, onSave }) {
  const sources = citedPages(turn.text, turn.pages)
  const lines = turn.text.split('\n').filter(line => line.trim())
  return <div className="answer">
    {lines.map((line, i) => <p key={i} className={/^[-•] /.test(line) ? 'item' : ''}>
      <Line text={line.replace(/^[-•] /, '')} turn={turn} onMark={onMark} onPage={onPage}/>
    </p>)}
    {!turn.running && sources.length > 0 && <ul className="sources">{sources.map(page => <li key={page.number}>
      <button onClick={() => onPage(turn.id, page)}><span>{page.number}</span>{page.document}, page {page.page}</button></li>)}</ul>}
    {turn.problems && <Checked problems={turn.problems}/>}
    {turn.definitions?.length > 0 && <p className="aside">Uses the definition of {turn.definitions.map((d, i) => <span key={d.term}>{i > 0 && ' and '}
      <button title={d.meaning} onClick={() => onTab(':definitions')}>{d.term}</button></span>)}.</p>}
    {onSave && turn.recipe && !turn.running && <Save turn={turn} onSave={onSave} onOpen={() => onTab(':reports')}/>}
    {turn.mode === 'exact' && <p className="aside">The language model is unavailable, so this was calculated directly. {turn.note}</p>}
  </div>
}

// `load` returns tables, documents and suggested questions. `files` is present when the visitor may change them.
export default function Workspace({ load, path, token, pdf, files, heading, note, account }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [turns, setTurns] = useState([])
  const [view, setView] = useState({ turn: null, tab: '', marked: null, page: null })
  const [question, setQuestion] = useState('')
  const running = useRef(null)
  const count = useRef(0)
  const end = useRef(null)
  const input = useRef(null)
  const sheet = useRef(null)
  const thread = useRef(crypto.randomUUID())
  const location = useLocation()
  const navigate = useNavigate()
  const busy = turns.at(-1)?.running
  const waiting = turns.at(-1)?.outcome === 'needs_input'

  useEffect(() => {
    load().then(loaded => {
      setData(loaded)
      setView(v => v.turn ? v : { ...v, tab: firstTab(loaded) })
    }).catch(() => setFailed(true))
  }, [load])

  // `report` runs a saved report: its address, shown under its title.
  const send = useCallback(async (text, report) => {
    if (running.current || text.trim().length < 2) return
    const controller = running.current = new AbortController()
    const id = ++count.current
    const update = event => setTurns(all => all.map(t => t.id === id ? apply(t, event) : t))
    setQuestion('')
    let written = { text: '', sent: [] }
    setTurns(all => [...all, { id, question: text.trim(), text: '', sent: [], report, running: true, step: report ? 'Opening the report' : 'Sending the question' }])
    try {
      await ask(text.trim(), thread.current, event => {
        update(event)
        written = apply(written, event)
        // A development over time is easier to see than to read.
        if (event.type === 'rows') setView({ turn: id, tab: chartOf(event)?.kind === 'line' ? ':chart' : ':result', marked: null, page: null })
        // Without rows the page is the evidence, so open the first one that is cited.
        if (event.type === 'done' && !written.result) {
          const [page] = citedPages(written.text, written.pages)
          if (page) setView({ turn: id, tab: page.document, marked: null, page })
        }
        if (event.type === 'done' && event.status === 'needs_input') input.current?.focus()
      }, controller.signal, { path: report ?? path, token })
    } catch (error) {
      update({ type: 'error', message: controller.signal.aborted ? 'Stopped.' : error.message })
    } finally {
      running.current = null
    }
  }, [path, token])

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
    setView({ turn: null, tab: firstTab(data), marked: null, page: null })
    input.current?.focus()
  }

  // Deleted files take their conversations with them, on the server and here.
  const changed = async (action, forget) => {
    const outcome = await action()
    const loaded = await load()
    setData(loaded)
    if (!forget) return outcome
    running.current?.abort()
    thread.current = crypto.randomUUID()
    setTurns([])
    setView({ turn: null, tab: ':files', marked: null, page: null })
    return outcome
  }
  const manage = files && data && {
    files: data.files, limits: data.limits, admin: data.admin, agreed: files.agreed, onAgree: files.onAgree,
    onAdd: file => changed(() => files.add(file), data.files.some(f => f.name === file.name)),
    onRemove: id => changed(() => files.remove(id), true),
    onRemoveAll: () => changed(files.removeAll, true),
  }
  const reports = files && data && {
    reports: data.reports, busy: Boolean(busy), onRemove: id => changed(() => files.removeReport(id)),
    onRun: report => send(report.title, `/api/workspace/reports/${report.id}/ask`),
  }
  const definitions = data && {
    definitions: data.definitions, onDefine: files && (d => changed(() => files.define(d))), onRemove: id => changed(() => files.removeDefinition(id)),
  }
  const save = files && ((title, { question, sql, searches, definitions, files: names }) =>
    changed(() => files.save({ title, question, sql, searches, definitions, files: names })))
  const empty = Boolean(manage) && !data.files.length
  const closed = Boolean(files) && (!data || empty)
  const mark = (turn, { row, column }) => setView({ turn, tab: ':result', marked: { row, column }, page: null })
  const openPage = (turn, page) => setView({ turn, tab: page.document, marked: null, page })
  const openTab = (turn, tab) => {
    setView({ turn, tab, marked: null, page: null })
    if (window.innerWidth <= 900) sheet.current?.scrollIntoView({ block: 'start' })
  }
  const shown = turns.find(t => t.id === view.turn)

  return <div className="desk">
    <header><Brand href="/"/>{note && <p>{note}</p>}
      {turns.length > 0 && <button className="fresh" onClick={restart}>New conversation</button>}{account}</header>
    <main className={empty ? 'empty' : ''}>
      <section className="talk" aria-label="Conversation">
        <div className="log" tabIndex={0} role="region" aria-label="Questions and answers">
          {!turns.length && <div className="start">
            <h1>{heading}</h1>
            <p>{files && !data && !failed ? 'Opening your workspace…' : empty ? 'Add a spreadsheet or a document to begin.' : 'Every answer comes with the rows and pages behind it.'}</p>
            {failed && <p role="alert">The workspace could not be loaded. Refresh the page to try again.</p>}
            <ul>{data?.questions.map(q => <li key={q}><button onClick={() => send(q)}>{q}</button></li>)}</ul>
          </div>}
          {turns.map(turn => <article key={turn.id} className={shown?.id === turn.id ? 'current' : ''}>
            <h2>{turn.question}</h2>
            {turn.text && <Answer turn={turn} onMark={mark} onPage={openPage} onTab={tab => openTab(turn.id, tab)} onSave={save}/>}
            {turn.running && !turn.text && <p className="step">{turn.step}…</p>}
            {turn.error && <p className="problem">{turn.error} {turn === turns.at(-1) && <button onClick={() => send(turn.question, turn.report)}>Ask again</button>}</p>}
            {turn.result && shown?.id !== turn.id && <button className="reopen" onClick={() => openTab(turn.id, ':result')}>Show its rows</button>}
          </article>)}
          <div ref={end}/>
        </div>
        <p className="spoken" aria-live="polite">{busy ? turns.at(-1).step : turns.length ? turns.at(-1).error ?? 'Answer ready' : ''}</p>
        <form onSubmit={e => { e.preventDefault(); send(question) }}>
          <input ref={input} aria-label={waiting ? 'Your reply' : 'Question'} placeholder={waiting ? 'Type your reply' : turns.length ? 'Ask a follow-up' : 'Ask a question'} value={question} disabled={closed} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          {busy ? <button type="button" aria-label="Stop" onClick={() => running.current?.abort()}><Square size={15} fill="currentColor"/></button> :
            <button aria-label="Ask" disabled={question.trim().length < 2}><ArrowUp size={20}/></button>}
        </form>
      </section>
      {data && <Sheet ref={sheet} tables={data.tables} documents={data.documents ?? []} definitions={definitions} manage={manage} reports={reports} onCell={mark} pdf={pdf} turn={shown} tab={view.tab} marked={view.marked} page={view.page}
        onTab={tab => setView(v => ({ ...v, tab, marked: null, page: null }))}/>}
    </main>
  </div>
}
