import { useEffect, useRef, useState } from 'react'
import { columnLetter, formatNumber, markFigures, unwrap } from './lib/cells'

function Grid({ columns, numeric, rows, marked }) {
  const target = useRef(null)
  useEffect(() => {
    if (marked) target.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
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
  useEffect(() => { target.current?.scrollIntoView({ block: 'start' }) }, [page])
  return <div className="pages" tabIndex={0} role="region" aria-label={document.name}>
    {document.pages.map(unwrap).map((text, i) => {
      const cited = page?.page === i + 1
      return <article key={i} ref={cited ? target : null} className={cited ? 'cited' : ''} aria-label={`Page ${i + 1}`}>
        {(cited ? markFigures(text, turn?.text ?? '', turn?.result) : [text]).map((part, k) => part.mark ? <mark key={k}>{part.mark}</mark> : part)}
      </article>
    })}
  </div>
}

export default function Sheet({ tables, documents, turn, tab, onTab, marked, page }) {
  const table = tables.find(t => t.name === tab)
  const document = documents.find(d => d.name === tab)
  const result = table || document ? null : turn?.result
  const current = table?.name ?? document?.name ?? 'result'
  const active = useRef(null)
  useEffect(() => { active.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' }) }, [current])
  const tabs = [...(turn?.result ? [{ id: 'result', label: 'Result' }] : []), ...tables.map(t => ({ id: t.name, label: t.file })),
    ...documents.map(d => ({ id: d.name, label: d.name }))]
  const count = table ? table.rows : result?.rows.length
  const shown = table ? table.preview.length : result?.rows.length
  const status = document ? (page ? `Page ${page.page} of ${document.pages.length}` : `${document.pages.length} pages`) :
    count === undefined ? '' : result?.truncated ? `First ${shown} rows` : shown < count ? `Showing ${shown} of ${count} rows` :
      `${count} ${count === 1 ? 'row' : 'rows'}`
  return <section className="sheet" aria-label="Sources behind the answer">
    {result ? <Formula key={`sql-${turn.id}`} sql={turn.sql}/> : <p className="formula about">
      {table && `${table.file} has ${table.rows} rows and ${table.columns.length} columns`}
      {document && <><span>{page ? 'Marked figures also appear in the answer or its rows' : 'Text of the document'}</span>
        <a href={`/api/demo/files/${document.name}#page=${page?.page ?? 1}`} target="_blank" rel="noreferrer">Open PDF</a></>}</p>}
    {result && <Grid key={`rows-${turn.id}`} {...result} marked={marked}/>}
    {table && <Grid key={`table-${table.name}`} columns={table.columns.map(c => c.name)}
      numeric={table.columns.map(c => /^(BIGINT|DECIMAL)/.test(c.type))} rows={table.preview}/>}
    {document && <Pages key={`pages-${document.name}`} document={document} page={page} turn={turn}/>}
    {!result && !table && !document && <div/>}
    <footer>
      <div className="tabs" role="group" aria-label="Sources">
        {tabs.map(({ id, label }) => <button key={id} ref={id === current ? active : null} aria-pressed={id === current} onClick={() => onTab(id)}>{label}</button>)}
      </div>
      {status && <span>{status}</span>}
    </footer>
  </section>
}
