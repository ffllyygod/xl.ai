import { useEffect, useRef, useState } from 'react'
import { columnLetter, formatNumber } from './lib/cells'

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

export default function Sheet({ tables, turn, tab, onTab, marked }) {
  const table = tables.find(t => t.name === tab)
  const result = table ? null : turn?.result
  const tabs = [...(turn?.result ? [{ id: 'result', label: 'Result' }] : []), ...tables.map(t => ({ id: t.name, label: t.file }))]
  const count = table ? table.rows : result?.rows.length
  const shown = table ? table.preview.length : result?.rows.length
  return <section className="sheet" aria-label="Data behind the answer">
    {result ? <Formula key={`sql-${turn.id}`} sql={turn.sql}/> : <p className="formula about">{table && `${table.file} has ${table.rows} rows and ${table.columns.length} columns`}</p>}
    {result && <Grid key={`rows-${turn.id}`} {...result} marked={marked}/>}
    {table && <Grid key={`table-${table.name}`} columns={table.columns.map(c => c.name)}
      numeric={table.columns.map(c => /^(BIGINT|DECIMAL)/.test(c.type))} rows={table.preview}/>}
    <footer>
      <div className="tabs" role="group" aria-label="Sheets">
        {tabs.map(({ id, label }) => <button key={id} aria-pressed={id === (table ? table.name : 'result')} onClick={() => onTab(id)}>{label}</button>)}
      </div>
      {count !== undefined && <span>{result?.truncated ? `First ${shown} rows` : shown < count ? `Showing ${shown} of ${count} rows` : `${count} ${count === 1 ? 'row' : 'rows'}`}</span>}
    </footer>
  </section>
}
