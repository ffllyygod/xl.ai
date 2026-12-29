import { useMemo, useState } from 'react'
import Chart from '../Chart'
import { chartOf } from '../lib/chart'
import invoices from '../lib/invoices.json'
import { totals } from '../lib/field'

const files = [[3, 'March'], [6, 'June'], [9, 'September'], [12, 'December']]
const sql = 'SELECT supplier, sum(total_eur) AS total_eur FROM invoices GROUP BY supplier ORDER BY total_eur DESC'

// The report keeps its query. Only the file under it changes.
export default function Months() {
  const [until, setUntil] = useState(3)
  const held = useMemo(() => invoices.filter(i => i.month <= until), [until])
  const result = useMemo(() => ({ columns: ['supplier', 'total_eur'], numeric: [false, true], truncated: false,
    rows: totals(held).map(s => [s.supplier, s.total.toFixed(2)]) }), [held])
  return <div className="monthly">
    <div className="stack" role="group" aria-label="File the report runs on">{files.map(([month, name]) =>
      <button key={month} aria-pressed={until === month} onClick={() => setUntil(month)}>
        <strong>invoices.csv</strong><span>up to {name}, {invoices.filter(i => i.month <= month).length} rows</span></button>)}</div>
    <div className="sheet report">
      <div className="formula"><span>Same query</span><code>{sql}</code></div>
      <Chart chart={chartOf(result)} rows={result.rows} onCell={null}/>
    </div>
  </div>
}
