import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, X } from 'lucide-react'
import Chart from './Chart'
import { formatNumber } from './lib/cells'
import { asked, dateColumns, drawing, groupBy, groupings, isNumber, longDay, measures, open, position, sameColumns, sortBy, start, untouched } from './lib/view'

const MODES = [['all', 'All days'], ['one', 'One day'], ['span', 'Period']]

function Days({ view, result, columns, onChange }) {
  const days = result?.days
  const one = view.first ?? days?.first ?? ''
  const go = first => onChange({ mode: 'one', first, last: null })
  const change = mode => onChange({ mode, first: mode === 'span' ? days?.from ?? null : null, last: null })
  const limits = { min: days?.from ?? undefined, max: days?.to ?? undefined }
  return <div className="days">
    <div className="modes" role="group" aria-label="Days to show">{MODES.map(([mode, label]) => <button key={mode} aria-pressed={view.mode === mode} onClick={() => view.mode !== mode && change(mode)}>{label}</button>)}</div>
    {columns.length > 1 && view.mode !== 'all' && <select aria-label="Date column" value={view.day} onChange={e => onChange({ day: e.target.value, first: null, last: null })}>{columns.map(c => <option key={c}>{c}</option>)}</select>}
    {view.mode === 'one' && <div className="step">
      <button aria-label="Previous day with rows" disabled={!days?.previous} onClick={() => go(days.previous)}><ChevronLeft size={18}/></button>
      <input type="date" aria-label="Day" value={one} {...limits} onChange={e => e.target.value && go(e.target.value)}/>
      <button aria-label="Next day with rows" disabled={!days?.next} onClick={() => go(days.next)}><ChevronRight size={18}/></button></div>}
    {view.mode === 'span' && <div className="step">
      <input type="date" aria-label="First day" value={view.first ?? days?.first ?? ''} {...limits} onChange={e => onChange({ first: e.target.value || null })}/><span>to</span>
      <input type="date" aria-label="Last day" value={view.last ?? days?.last ?? ''} {...limits} onChange={e => onChange({ last: e.target.value || null })}/></div>}
  </div>
}

function Rows({ result, view, table, busy, onSort, onOpen }) {
  const box = useRef(null)
  useEffect(() => { box.current.scrollTop = 0 }, [result])
  // The first name in a row opens everything about it. A group opens its rows.
  const link = view.group ? 0 : result.columns.findIndex(c => c.type === 'VARCHAR')
  const group = view.group ?? { column: table.columns[link]?.name, by: 'value' }
  return <div ref={box} className={`grid rows${busy ? ' busy' : ''}`} tabIndex={0} role="region" aria-label={`Rows of ${table.file}`} aria-busy={busy}>
    <table>
      <thead><tr><td/>{result.columns.map((c, i) => <th key={i} scope="col" className={isNumber(c) ? 'number' : ''} aria-sort={view.sort === i ? view.down ? 'descending' : 'ascending' : undefined}>
        <button title={`Sort by ${c.name}`} onClick={() => onSort(i, isNumber(c))}>{c.name}{view.sort === i && (view.down ? <ArrowDown size={14} aria-hidden="true"/> : <ArrowUp size={14} aria-hidden="true"/>)}</button></th>)}</tr></thead>
      <tbody>{result.rows.map((cells, r) => <tr key={r}><th scope="row">{result.offset + r + 1}</th>{cells.map((value, c) => {
        const number = isNumber(result.columns[c]), blank = value === null || value === ''
        const shown = blank ? c === link && view.group ? 'Blank' : '' : number ? formatNumber(value) : value
        return <td key={c} className={number ? 'number' : ''} title={shown.length > 40 ? shown : undefined}>{c === link && (view.group || !blank) ? <button onClick={() => onOpen(group, value)}>{shown}</button> : shown}</td>
      })}</tr>)}</tbody>
    </table>
    {!result.rows.length && <p className="empty">{result.days?.first && view.mode === 'one' ? `No rows on ${longDay(result.days.first)}. Use the arrows to go to the nearest day that has some.` : 'No rows match.'}</p>}
  </div>
}

// Look through one table without asking a question. `explore` fetches a view, always over all rows.
export default function Explore({ table, explore }) {
  const [view, setView] = useState(() => start(table))
  const [found, setFound] = useState(null)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [drawn, setDrawn] = useState(false)
  const [tries, setTries] = useState(0)
  const typed = useRef('')
  const same = untouched(view, table)
  const known = useMemo(() => ({ columns: table.columns, rows: table.preview, total: table.rows, offset: 0, page: 50, days: null }), [table])
  useEffect(() => {
    if (same) {
      setBusy(false)
      setProblem('')
      return
    }
    const controller = new AbortController()
    const wait = typed.current === view.find ? 0 : 350 // While somebody is typing.
    typed.current = view.find
    setBusy(true)
    const timer = setTimeout(() => explore(table.name, asked(view), controller.signal).then(result => {
      setFound({ result, view })
      setProblem('')
      setBusy(false)
    }).catch(error => {
      if (controller.signal.aborted) return
      setProblem(error.message)
      setBusy(false)
    }), wait)
    return () => { clearTimeout(timer); controller.abort() }
  }, [view, same, table.name, explore, tries])

  const groups = useMemo(() => groupings(table), [table])
  const numbers = measures(table), dates = dateColumns(table)
  // The rows on the page keep the headings they came with until the next ones arrive.
  const shown = useMemo(() => same ? { result: known, view } : found ?? (table.daily ? null : { result: known, view: start(table) }), [same, known, view, found, table])
  const result = shown?.result
  const chart = useMemo(() => shown && !same ? drawing(shown.result, shown.view) : null, [shown, same])
  const daily = dates.length > 0 && !view.group && view.only.some(o => o.by === 'value') ? groups.find(g => g.column === view.day && g.by === 'day') : null
  const change = part => setView(v => ({ ...v, offset: 0, ...part }))
  const turn = offset => setView(v => ({ ...v, offset }))
  return <div className="explore">
    <div className="tools" role="group" aria-label="Choose what to see">
      {dates.length > 0 && <Days view={view} result={found?.result} columns={dates} onChange={change}/>}
      <input type="search" aria-label={`Find in ${table.file}`} placeholder="Find a name" maxLength={100} value={view.find} onChange={e => change({ find: e.target.value })}/>
      {groups.length > 0 && <label>Group by<select value={view.group ? `${view.group.by} ${view.group.column}` : ''} onChange={e => setView(v => groupBy(v, groups.find(g => `${g.by} ${g.column}` === e.target.value) ?? null))}>
        <option value="">Nothing</option>{groups.map(g => <option key={`${g.by} ${g.column}`} value={`${g.by} ${g.column}`}>{g.label}</option>)}</select></label>}
      {view.group && numbers.length > 0 && <label>Figures for<select value={view.measure ?? ''} onChange={e => change({ measure: e.target.value })}>{numbers.map(n => <option key={n}>{n}</option>)}</select></label>}
      {(chart || daily || drawn) && <button className="draw" onClick={() => {
        if (!drawn && !chart) setView(v => groupBy(v, daily))
        setDrawn(!drawn)
      }}>{drawn ? 'Show rows' : 'Show chart'}</button>}
    </div>
    {view.only.length > 0 && <p className="chips">
      {view.only.map((o, i) => <button key={i} aria-label={`Remove ${o.column} ${o.value ?? 'blank'}`} onClick={() => change({ only: view.only.filter((_, k) => k !== i) })}>{o.column}: <b>{o.value ?? 'blank'}</b><X size={14} aria-hidden="true"/></button>)}
      <button className="reset" onClick={() => { setDrawn(false); change({ only: [], group: null, sort: null }) }}>Show all</button></p>}
    {problem && <p className="trouble" role="alert">{problem} <button onClick={() => setTries(n => n + 1)}>Try again</button></p>}
    {drawn && chart ? <Chart key={JSON.stringify(asked(shown.view))} chart={chart} rows={result.rows}/> :
      result ? <Rows result={result} view={shown.view} table={table} busy={busy} onSort={(i, number) => sameColumns(shown.view, view) && setView(v => sortBy(v, i, number))} onOpen={(group, value) => { setDrawn(false); setView(v => open(v, group, value)) }}/> :
        <p className="empty">{problem ? '' : 'Reading the latest day…'}</p>}
    <div className="turn"><span role="status">{busy ? 'Reading…' : result ? position(result, shown.view.group) : ''}</span>
      {result?.total > result?.page && <><button disabled={busy || !result.offset} onClick={() => turn(Math.max(0, result.offset - result.page))}>Previous</button>
        <button disabled={busy || result.offset + result.page >= Math.min(result.total, 100000)} onClick={() => turn(result.offset + result.page)}>Next</button></>}</div>
  </div>
}
