import { useEffect, useMemo, useRef, useState } from 'react'
import Chart from './Chart'
import Connect from './Connect'
import Definitions from './Definitions'
import Explore from './Explore'
import Files from './Files'
import Reports from './Reports'
import Sent from './Sent'
import Trace from './Trace'
import { chartOf } from './lib/chart'
import { columnLetter, formatNumber, markFigures, unwrap } from './lib/cells'
import { reveal } from './lib/reveal'
import { day } from './lib/connect'

function Grid({ columns, numeric, rows, marked }) {
  const target = useRef(null)
  useEffect(() => {
    if (marked) reveal(target.current, target.current?.closest('.grid'))
  }, [marked])
  return <div className="grid" tabIndex={0} role="region" aria-label="Rows">
    <table>
      <thead>
        <tr className="letters" aria-hidden="true"><td/>{columns.map((name, i) => <td key={name}>{columnLetter(i)}</td>)}</tr>
        <tr><th scope="row">1</th>{columns.map((name, i) => <th key={name} scope="col" className={numeric[i] ? 'number' : ''}>{name}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((cells, r) => <tr key={r}>
          <th scope="row">{r + 2}</th>
          {cells.map((value, c) => {
            const on = marked?.row === r && marked?.column === c
            return <td key={c} ref={on ? target : null} className={`${numeric[c] ? 'number' : ''}${on ? ' marked' : ''}`}>
              {value === null || value === '' ? '' : numeric[c] ? formatNumber(value) : String(value)}
            </td>
          })}
        </tr>)}
      </tbody>
    </table>
    {!rows.length && <p className="empty">No rows matched.</p>}
  </div>
}

function Formula({ sql }) {
  const [open, setOpen] = useState(false)
  return <div className="formula">
    <button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide SQL' : 'Show SQL'}</button>
    <code className={open ? 'open' : ''}>{sql}</code>
  </div>
}

function Pages({ document, page, turn }) {
  const target = useRef(null)
  useEffect(() => { reveal(target.current, target.current?.closest('.pages'), true) }, [page])
  return <div className="pages" tabIndex={0} role="region" aria-label={document.name}>
    {document.pages.map(unwrap).map((text, i) => {
      const cited = page?.page === i + 1
      return <article key={i} ref={cited ? target : null} className={cited ? 'cited' : ''} aria-label={`Page ${i + 1}`}>
        {(cited ? markFigures(text, turn?.text ?? '', turn?.result) : [text]).map((part, k) => part.mark ? <mark key={k}>{part.mark}</mark> : part)}
      </article>
    })}
  </div>
}

// The demo gives a link to each PDF. Private files need a login, so there `pdf` opens the file itself and may fail.
function Open({ document, page, pdf, isPrivate }) {
  const [problem, setProblem] = useState('')
  if (!/\.pdf$/i.test(document.name)) return null
  if (!isPrivate) return <a href={pdf(document, page)} target="_blank" rel="noreferrer">Open PDF</a>
  return <button onClick={() => { setProblem(''); pdf(document, page).catch(error => setProblem(error.message)) }}>{problem || 'Open PDF'}</button>
}

// Tabs that are not files start with a colon, which no file or table name can.
export default function Sheet({ tables, documents, definitions, manage, reports, connect, turn, tab, onTab, onCell, marked, page, pdf, explore }) {
  const chart = useMemo(() => chartOf(turn?.result), [turn?.result])
  const tabs = [
    turn?.result && { id: ':result', label: 'Result' }, // Tabs of the answer, of the workspace, then the files.
    chart && { id: ':chart', label: 'Chart' },
    turn?.sent.length > 0 && { id: ':sent', label: 'Sent to the model' },
    turn?.trace && { id: ':trace', label: 'How it was made' },
    manage && { id: ':files', label: 'Your data', group: 1 },
    reports && { id: ':reports', label: 'Reports', group: 1 },
    definitions && { id: ':definitions', label: 'Definitions', group: 1 },
    connect && { id: ':connect', label: 'Connect an assistant', group: 1 },
    ...tables.filter(t => !t.database).map(t => ({ id: t.name, label: t.file, group: 2 })), ...documents.map(d => ({ id: d.name, label: d.name, group: 2 })),
    ...tables.filter(t => t.database).map(t => ({ id: t.name, label: t.file, group: 3 })),
  ].filter(Boolean)
  const current = tabs.some(t => t.id === tab) ? tab : tabs[0]?.id
  const table = tables.find(t => t.name === current)
  const document = documents.find(d => d.name === current)
  const result = [':result', ':chart'].includes(current) ? turn.result : null
  const active = useRef(null)
  useEffect(() => { reveal(active.current, active.current?.closest('.tabs')) }, [current])
  const count = table ? table.rows : result?.rows.length
  const shown = table ? table.preview.length : result?.rows.length
  const status = document ? (page ? `Page ${page.page} of ${document.pages.length}` : `${document.pages.length} ${document.pages.length === 1 ? 'page' : 'pages'}`) :
    count === undefined || table && explore ? '' : result?.truncated ? `First ${shown} rows` : shown < count ? `Showing ${shown} of ${count} rows` :
      `${count} ${count === 1 ? 'row' : 'rows'}`
  const about = { ':files': 'Files and databases of this workspace', ':reports': 'Saved reports', ':definitions': 'Your company’s own words', ':connect': 'Use these sources from another program', ':sent': `For “${turn?.question}”`, ':trace': `For “${turn?.question}”` }[current]
  return <section className="sheet" aria-label="Sources behind the answer">
    {result ? <Formula key={`sql-${turn.id}`} sql={turn.sql}/> : <p className="formula about">
      {about && <span className="fits">{about}</span>}
      {table && (table.database ? explore ? `${table.file} in ${table.database}, read live` : `${table.file} from ${table.database}, as it was on ${day(table.read_at)}. Questions read it live.` : `${table.file} has ${table.rows} rows and ${table.columns.length} columns`)}
      {document && <><span>{page ? 'Marked figures also appear in the answer or its rows' : 'Text of the document'}</span>
        <Open key={document.name} document={document} page={page?.page ?? 1} pdf={pdf} isPrivate={Boolean(manage)}/></>}</p>}
    {current === ':result' && <Grid key={`rows-${turn.id}`} {...result} marked={marked}/>}
    {current === ':chart' && <Chart key={`chart-${turn.id}`} chart={chart} rows={result.rows} onCell={cell => onCell(turn.id, cell)}/>}
    {current === ':sent' && <Sent calls={turn.sent}/>}
    {current === ':trace' && <Trace trace={turn.trace} saved={Boolean(turn.savedAt)} sql={turn.sql} result={turn.result}/>}
    {current === ':files' && <Files {...manage}/>}
    {current === ':reports' && <Reports {...reports}/>}
    {current === ':definitions' && <Definitions {...definitions}/>}
    {current === ':connect' && <Connect {...connect}/>}
    {table && explore && <Explore key={`table-${table.name}`} table={table} explore={explore}/>}
    {table && !explore && <Grid key={`table-${table.name}`} columns={table.columns.map(c => c.name)}
      numeric={table.columns.map(c => /^(BIGINT|DECIMAL|DOUBLE)/.test(c.type))} rows={table.preview}/>}
    {document && <Pages key={`pages-${document.name}`} document={document} page={page} turn={turn}/>}
    {!current && <div/>}
    <footer>
      <div className="tabs" role="group" aria-label="Sources">
        {tabs.map(({ id, label, group }, i) => <button key={id} className={i && group !== tabs[i - 1].group ? 'next' : ''} ref={id === current ? active : null} aria-pressed={id === current} onClick={() => onTab(id)}>{label}</button>)}
      </div>
      {status && <span>{status}</span>}
    </footer>
  </section>
}
