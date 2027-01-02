import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowUp, Check, Database, Plus, Square } from 'lucide-react'
import Answer from './Answer'
import Brand from './Brand'
import Pick from './Pick'
import Sheet from './Sheet'
import { ask } from './lib/events'
import { chartOf } from './lib/chart'
import { citedPages } from './lib/cells'
import { carry, chosen } from './lib/sources'
import { apply, begin } from './lib/turn'
import './workspace.css'

// What has happened so far. An answer can take a while, and each step says something about where it comes from.
function Steps({ turn }) {
  const done = turn.text ? [] : turn.steps.slice(0, -1).slice(-5)
  return <ol className="steps">{done.map((step, i) => <li key={i}><Check size={16} aria-hidden="true"/>{step}</li>)}<li className="now"><i aria-hidden="true"/>{turn.step}</li></ol>
}

const Suggested = ({ questions, onAsk }) => <ul>{questions.map(q => <li key={q}><button onClick={() => onAsk(q)}>{q}</button></li>)}</ul>

const NONE = []
const scopeOf = scope => (scope ?? NONE).map(s => s.id).join()
const firstTab = data => data.first ?? data.tables[0]?.name ?? data.documents[0]?.name ?? ':files'

// `load` returns tables, documents and suggested questions, for one subject also `groups` of questions, what it is `about` and the `first` tab to open. `files` is present when the visitor may change them.
export default function Workspace({ load, path, token, pdf, explore, files, heading, note, account, opening }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [turns, setTurns] = useState([])
  const [view, setView] = useState({ turn: null, tab: '', marked: null, page: null })
  const [question, setQuestion] = useState('')
  const [left, setLeft] = useState(() => new Set()) // Sources the next question leaves out.
  const [wanted, setWanted] = useState(null) // What a button outside "Your data" asked for there: { what: 'files' or 'database' }.
  const onShown = useCallback(() => setWanted(null), []) // Always the same function, or every keystroke would move the focus again.
  const [pane, setPane] = useState('talk') // Small screens show either the conversation or its sources.
  const running = useRef(null)
  const count = useRef(0)
  const log = useRef(null)
  const follow = useRef(true)
  const input = useRef(null)
  const thread = useRef(crypto.randomUUID())
  const location = useLocation()
  const navigate = useNavigate()
  const busy = turns.at(-1)?.running
  const sources = data?.sources ?? NONE
  const used = chosen(sources, left)
  const narrowed = used.length < sources.length
  const latest = useRef(null)
  latest.current = narrowed ? used : null
  // Another choice of sources starts a conversation of its own, so that no earlier answer brings in what was left out.
  const changedScope = turns.length > 0 && scopeOf(turns.at(-1).scope) !== scopeOf(narrowed ? used : null)
  const waiting = !changedScope && turns.at(-1)?.outcome === 'needs_input'
  const fresh = useRef(false)
  fresh.current = changedScope
  const known = useRef(NONE) // The latest sources, also for several uploads that began with the same page.
  const arrived = useCallback(loaded => {
    const before = known.current, now = known.current = loaded.sources ?? NONE
    setLeft(old => carry(old, before, now))
    setData(loaded)
  }, [])

  useEffect(() => {
    load().then(loaded => {
      arrived(loaded)
      setView(v => v.turn ? v : { ...v, tab: firstTab(loaded) })
      if (loaded.files?.length === 0 && !loaded.connections?.length) setPane('sources')
    }).catch(() => setFailed(true))
  }, [load, arrived])

  // `report` runs a saved report: its address, shown under its title.
  const send = useCallback(async (text, report) => {
    if (running.current || !text.trim()) return
    const scope = report ? null : latest.current
    if (scope?.length === 0) return
    if (!report && fresh.current) thread.current = crypto.randomUUID()
    const controller = running.current = new AbortController()
    const id = ++count.current
    const update = event => setTurns(all => all.map(t => t.id === id ? apply(t, event) : t))
    setQuestion('')
    setPane('talk')
    follow.current = true
    // The rows of an earlier answer would look like the source of this one.
    setView(v => ({ turn: id, tab: [':result', ':chart', ':sent', ':trace'].includes(v.tab) ? '' : v.tab, marked: null, page: null }))
    let written = begin(id, text.trim())
    setTurns(all => [...all, begin(id, text.trim(), { scope, ...report && { report, step: 'Opening the report' } })])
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
      }, controller.signal, { path: report ?? path, token, sources: scope?.map(s => s.id) })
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

  // Follow a growing answer until its question reaches the top, or until the reader scrolls.
  useEffect(() => {
    const box = log.current, latest = box?.querySelector('article:last-of-type')
    if (!latest || !follow.current) return
    const top = box.scrollTop + latest.getBoundingClientRect().top - box.getBoundingClientRect().top - 16
    box.scrollTop = Math.min(top, box.scrollHeight - box.clientHeight)
  }, [turns])
  const release = () => { follow.current = false }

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
    arrived(await load())
    if (!forget) return outcome
    running.current?.abort()
    thread.current = crypto.randomUUID()
    setTurns([])
    setView({ turn: null, tab: ':files', marked: null, page: null })
    return outcome
  }
  const openData = what => {
    setView(v => ({ ...v, tab: ':files', marked: null, page: null }))
    setPane('sources')
    setWanted({ what })
  }
  const manage = files && data && {
    wanted, onShown,
    id: data.id, files: data.files, limits: data.limits, admin: data.admin, agreed: files.agreed, onAgree: files.onAgree,
    onAdd: file => changed(() => files.add(file), data.files.some(f => f.name === file.name)),
    onRemove: id => changed(() => files.remove(id), true),
    onRemoveAll: () => changed(files.removeAll, true),
    connections: data.connections ?? NONE,
    databases: {
      look: files.look, tablesOf: files.tablesOf, connect: connection => changed(() => files.connect(connection)),
      sync: id => changed(() => files.sync(id)),
      change: (id, tables) => changed(() => files.changeTables(id, tables), true), remove: id => changed(() => files.disconnect(id), true),
    },
  }
  const reports = files && data && {
    reports: data.reports, busy: Boolean(busy), onRemove: id => changed(() => files.removeReport(id)),
    onRun: report => send(report.title, `/api/workspace/reports/${report.id}/ask`),
  }
  const connect = data && (files || !data.groups) && { // The shared share prices have no address for assistants.
    keys: data.keys ?? [], admin: data.admin, onCreate: files && (async name => {
      const made = await files.addKey(name)
      load().then(arrived, () => {}) // The key is shown only once, so it must not wait for the list or get lost with it.
      return made
    }), onRemove: id => changed(() => files.removeKey(id)),
  }
  const definitions = data?.definitions && {
    definitions: data.definitions, onDefine: files && (d => changed(() => files.define(d))), onRemove: id => changed(() => files.removeDefinition(id)),
  }
  const save = files && ((title, { question, sql, searches, definitions, files: names }) =>
    changed(() => files.save({ title, question, sql, searches, definitions, files: names })))
  const hunt = !data || data.groups ? null : files && data.tables.some(t => t.daily) ? '/workspace/stocks' : data.stocks ? '/stocks' : null
  const empty = Boolean(manage) && !sources.length
  const closed = Boolean(files) && (!data || empty)
  // Pointing at a figure marks its cell. Choosing it also opens the sources on a small screen.
  const mark = (turn, { row, column }, chosen) => {
    setView({ turn, tab: ':result', marked: { row, column }, page: null })
    if (chosen) setPane('sources')
  }
  const openPage = (turn, page) => {
    setView({ turn, tab: page.document, marked: null, page })
    setPane('sources')
  }
  const openTab = (turn, tab) => {
    setView({ turn, tab, marked: null, page: null })
    setPane('sources')
  }
  const shown = turns.find(t => t.id === view.turn)

  return <div className={`desk show-${pane}`}>
    <header><Brand href="/"/>{note && <p>{note}</p>}
      {manage && <button className="fresh add-data" onClick={() => openData('files')}><Plus size={16} aria-hidden="true"/>Add data</button>}
      {turns.length > 0 && <button className="fresh" onClick={restart}>New conversation</button>}{account}</header>
    <nav className="panes" aria-label="View">{[['talk', 'Conversation'], ['sources', 'Sources']].map(([id, label]) =>
      <button key={id} aria-pressed={pane === id} onClick={() => setPane(id)}>{label}</button>)}</nav>
    <main>
      <h1 className="spoken">{heading}</h1>
      <section className="talk" aria-label="Conversation">
        <div ref={log} className="log" onWheel={release} onTouchMove={release} onKeyDown={release} tabIndex={0} role="region" aria-label="Questions and answers">
          {!turns.length && <div className="start">
            <h2>{heading}</h2>
            <p>{!data && !failed && (files || opening) ? opening ?? 'Opening your workspace…' : empty ? data.limits.connections ? 'Add a file or connect a database to begin.' : 'Add a file to begin.' : data?.about ?? 'Every answer comes with the rows and pages behind it.'}</p>
            {failed && <p role="alert">The workspace could not be loaded. Refresh the page to try again.</p>}
            {manage && data.admin && data.limits.connections > 0 && !data.connections?.length &&
              <button className="link-database" onClick={() => openData('database')}><Database size={18} aria-hidden="true"/>Connect a database</button>}
            {narrowed ? <p>Your question will use only {used.length ? used.map(s => s.name).join(', ') : 'the sources you choose below'}.</p> : data?.groups ? data.groups.map(g => <section key={g.title} className="group"><h3>{g.title}</h3><Suggested questions={g.questions} onAsk={send}/></section>) :
              <Suggested questions={data?.questions ?? NONE} onAsk={send}/>}
            {hunt && <p className="more"><Link to={hunt}>{hunt === '/stocks' ? 'Ask about Indian share prices in the daily stock hunt' : 'Open the daily stock hunt'}</Link></p>}
          </div>}
          {turns.map(turn => <article key={turn.id} className={shown?.id === turn.id ? 'current' : ''}>
            <h2>{turn.question}</h2>
            {turn.scope && <p className="scope">Only from {turn.scope.map(s => s.name).join(', ')}</p>}
            {turn.text && <Answer turn={turn} onMark={mark} onPage={openPage} onTab={tab => openTab(turn.id, tab)} onSave={save}
              onAgain={busy || waiting ? null : () => send(turn.question)}/>}
            {turn.running && <Steps turn={turn}/>}
            {turn.error && <p className="problem">{turn.error} {turn === turns.at(-1) && <button onClick={() => send(turn.question, turn.report)}>Ask again</button>}</p>}
            {turn.result && <button className="reopen rows" onClick={() => openTab(turn.id, ':result')}>Show its rows</button>}
          </article>)}
        </div>
        <p className="spoken" aria-live="polite">{busy ? turns.at(-1).step : turns.length ? turns.at(-1).error ?? 'Answer ready' : ''}</p>
        {(sources.length > 1 || narrowed) && <Pick sources={sources} left={left} onChange={setLeft} note={changedScope && 'Starts fresh, without the earlier answers'}/>}
        <form onSubmit={e => { e.preventDefault(); send(question) }}>
          <input ref={input} aria-label={waiting ? 'Your reply' : 'Question'} placeholder={waiting ? 'Type your reply' : turns.length && !changedScope ? 'Ask a follow-up' : 'Ask a question'} value={question} disabled={closed} maxLength={500} onChange={e => setQuestion(e.target.value)}/>
          {busy ? <button type="button" aria-label="Stop" onClick={() => running.current?.abort()}><Square size={15} fill="currentColor"/></button> :
            <button aria-label="Ask" disabled={question.trim().length < (waiting ? 1 : 2) || !closed && sources.length > 0 && !used.length}><ArrowUp size={20}/></button>}
        </form>
      </section>
      {data && <Sheet tables={data.tables} documents={data.documents ?? []} definitions={definitions} manage={manage} reports={reports} connect={connect} onCell={mark} pdf={pdf} explore={explore} turn={shown} tab={view.tab} marked={view.marked} page={view.page}
        onTab={tab => { onShown(); setView(v => ({ ...v, tab, marked: null, page: null })) }}/>}
    </main>
  </div>
}
