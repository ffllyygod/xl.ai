import { useCallback, useEffect, useRef, useState } from 'react'
import Answer from '../Answer'
import Sheet from '../Sheet'
import { chartOf } from '../lib/chart'
import { citedPages } from '../lib/cells'
import { apply, begin } from '../lib/turn'
import { still, useSeen } from './useSeen'
import '../workspace.css'

const pdf = (document, page) => `/api/demo/files/${document.name}#page=${page}`
const STEP = 520, WORD = 26 // Milliseconds. Real answers take longer, which the caption says.

const finish = (id, { question, events }) => events.reduce(apply, begin(id, question))

function evidence(turn) {
  if (turn.result) return { turn: turn.id, tab: chartOf(turn.result)?.kind === 'line' ? ':chart' : ':result', marked: null, page: null }
  const [page] = citedPages(turn.text, turn.pages)
  return page ? { turn: turn.id, tab: page.document, marked: null, page } : null
}

// Plays recorded answers of the demo in the real answer and source panels.
export default function Player({ recording }) {
  const { data, examples } = recording
  const [chosen, setChosen] = useState(0)
  const [turns, setTurns] = useState([])
  const [view, setView] = useState({ turn: null, tab: data.tables[0].name, marked: null, page: null })
  const [ref, seen] = useSeen(.3)
  const timer = useRef(null)
  const log = useRef(null)
  const example = examples[chosen]

  const play = useCallback((earlier, said) => {
    clearTimeout(timer.current)
    const id = earlier.length + 1
    const end = () => {
      const turn = finish(id, said)
      setTurns([...earlier, turn])
      setView(v => evidence(turn) ?? v)
    }
    if (still()) return end()
    let turn = begin(id, said.question)
    setTurns([...earlier, turn])
    let at = 0
    const next = () => {
      const event = said.events[at++]
      if (!event) return
      turn = apply(turn, event)
      setTurns([...earlier, turn])
      if (event.type === 'rows') setView(evidence(turn))
      if (event.type === 'done') return end()
      timer.current = setTimeout(next, event.type === 'step' ? STEP : event.type === 'token' ? WORD : 0)
    }
    timer.current = setTimeout(next, STEP)
  }, [])

  useEffect(() => {
    if (seen) play([], example)
    return () => clearTimeout(timer.current)
  }, [seen, example, play])
  useEffect(() => { // The latest question stays in view, with its answer below.
    const box = log.current, latest = box?.querySelector('article:last-of-type')
    if (latest) box.scrollTop += turns.length > 1 ? latest.getBoundingClientRect().top - box.getBoundingClientRect().top : -box.scrollTop
  }, [turns])

  const choose = index => {
    setTurns([])
    setView({ turn: null, tab: data.tables[0].name, marked: null, page: null })
    if (index === chosen) play([], example)
    else setChosen(index)
  }
  const mark = (turn, { row, column }) => setView({ turn, tab: ':result', marked: { row, column }, page: null })
  const openPage = (turn, page) => setView({ turn, tab: page.document, marked: null, page })
  const last = turns.at(-1)
  const replies = turns.length === 1 && last.outcome === 'needs_input' ? example.replies : null

  return <div ref={ref} className="player">
    <div className="picks" role="group" aria-label="Recorded questions">{examples.map((e, i) =>
      <button key={e.question} aria-pressed={i === chosen} onClick={() => choose(i)}>{e.label}</button>)}</div>
    <div className="desk window">
      <section className="talk" aria-label="Recorded answer">
        <div ref={log} className="log" tabIndex={0} role="region" aria-label="Question and answer">
          {(turns.length ? turns : [begin(0, example.question, { step: '' })]).map(turn => <article key={turn.id}>
            <h3>{turn.question}</h3>
            {turn.text && <Answer turn={turn} onMark={mark} onPage={openPage} onTab={tab => setView({ turn: turn.id, tab, marked: null, page: null })}/>}
            {turn.running && !turn.text && turn.step && <p className="step">{turn.step}…</p>}
          </article>)}
          {replies && <div className="replies" role="group" aria-label="Replies to try">{replies.map(reply =>
            <button key={reply.question} onClick={() => play([finish(1, example)], reply)}>{reply.question}</button>)}</div>}
        </div>
      </section>
      <Sheet tables={data.tables} documents={data.documents} definitions={{ definitions: data.definitions }} pdf={pdf} onCell={mark}
        turn={turns.find(t => t.id === view.turn)} tab={view.tab} marked={view.marked} page={view.page}
        onTab={tab => setView(v => ({ ...v, tab, marked: null, page: null }))}/>
    </div>
    <p className="caption">Recorded in the demo on {recording.on}, played faster. This answer took {example.seconds} seconds. Click a figure, a page number or a tab.</p>
  </div>
}
