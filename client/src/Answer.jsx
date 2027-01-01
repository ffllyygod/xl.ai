import { useState } from 'react'
import { Check, TriangleAlert } from 'lucide-react'
import { called, money, seconds } from './lib/trace'
import { address, citedPages, grouped, linkCells, splitCitations } from './lib/cells'

// A real button would be left out when someone selects the answer and copies it.
function Press({ onPress, ...more }) {
  return <span role="button" tabIndex={0} onClick={onPress} onKeyDown={event => {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onPress() }
  }} {...more}/>
}

function Line({ text, turn, onMark, onPage }) {
  return splitCitations(text, turn.pages).map((part, i) => part.page ?
    <Press key={i} className="cite" title={`${part.page.document}, page ${part.page.page}`}
      aria-label={`Source: ${part.page.document}, page ${part.page.page}`} onPress={() => onPage(turn.id, part.page)}>{part.page.number}</Press> :
    <Cells key={i} text={part} turn={turn} onMark={onMark}/>)
}

function Cells({ text, turn, onMark }) {
  return linkCells(text, turn.result).map((part, i) => typeof part === 'string' ? part :
    <Press key={i} className="cell" title={`Cell ${address(part.row, part.column)}`}
      aria-label={`${part.text}, cell ${address(part.row, part.column)}`}
      onMouseEnter={() => onMark(turn.id, part)} onFocus={() => onMark(turn.id, part)} onPress={() => onMark(turn.id, part, true)}>{part.text}</Press>)
}

export function Checked({ problems }) {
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

// Time, price and model of an answer in one line. It opens the details.
function Bill({ trace, saved, onOpen }) {
  const parts = saved ? ['$0', 'no model needed'] : [seconds(trace.seconds), trace.cost != null && money(trace.cost), ...called(trace)].filter(Boolean)
  return <p className="aside bill-line"><span>{parts.join(' · ')}</span> <button onClick={onOpen}>See how it was made</button></p>
}

const when = at => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }).format(new Date(at))

export default function Answer({ turn, onMark, onPage, onTab, onSave, onAgain }) {
  const sources = citedPages(turn.text, turn.pages)
  const lines = turn.text.split('\n').filter(line => line.trim())
  return <div className="answer">
    {lines.map((line, i) => <p key={i} className={/^[-•] /.test(line) ? 'item' : ''}>
      <Line text={grouped(line.replace(/^[-•] /, ''))} turn={turn} onMark={onMark} onPage={onPage}/>
    </p>)}
    {!turn.running && sources.length > 0 && <ul className="sources">{sources.map(page => <li key={page.number}>
      <button onClick={() => onPage(turn.id, page)}><span>{page.number}</span>{page.document}, page {page.page}</button></li>)}</ul>}
    {turn.problems && <Checked problems={turn.problems}/>}
    {turn.definitions?.length > 0 && <p className="aside">Uses the definition of {turn.definitions.map((d, i) => <span key={d.term}>{i > 0 && ' and '}
      <button title={d.meaning} onClick={() => onTab(':definitions')}>{d.term}</button></span>)}.</p>}
    {turn.savedAt && !turn.running && <p className="aside">Asked before, and nothing has changed since. This is the checked answer from {when(turn.savedAt)}. {onAgain && <button onClick={onAgain}>Ask the model again</button>}</p>}
    {turn.trace && !turn.running && <Bill trace={turn.trace} saved={Boolean(turn.savedAt)} onOpen={() => onTab(':trace')}/>}
    {onSave && turn.recipe && !turn.running && <Save turn={turn} onSave={onSave} onOpen={() => onTab(':reports')}/>}
    {turn.mode === 'exact' && <p className="aside">The language model is unavailable, so this was calculated directly. {turn.note}</p>}
  </div>
}
