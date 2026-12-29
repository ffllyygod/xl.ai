import { useState } from 'react'
import invoices from '../lib/invoices.json'
import { euro } from '../lib/field'

const sizes = invoices.map(i => ({ id: i.id, supplier: i.supplier, total: Number(i.total) })).sort((a, b) => b.total - a.total)
const most = sizes[0].total
const start = 10000

// One bar for each invoice, largest first. The bars above the limit are the ones the company calls large.
export default function Words() {
  const [typed, setTyped] = useState(String(start))
  const limit = Number(typed.replace(/[,\s]/g, ''))
  const valid = typed.trim() !== '' && Number.isFinite(limit) && limit >= 0
  const large = valid ? sizes.filter(i => i.total >= limit).length : 0
  return <div className="meaning">
    <div className="term">
      <p><strong>Large invoice</strong><br/>An invoice with a total of EUR <input aria-label="Limit in EUR" aria-invalid={!valid} inputMode="numeric" value={typed} maxLength={7}
        onChange={e => setTyped(e.target.value)}/> or more.</p>
      <div className="picks" role="group" aria-label="Limits to try">{[5000, 10000, 20000].map(n =>
        <button key={n} aria-pressed={limit === n} onClick={() => setTyped(String(n))}>EUR {n.toLocaleString('en-US')}</button>)}</div>
    </div>
    <div className="counted">
      <h3>How many large invoices did we receive?</h3>
      <p aria-live="polite">{valid ? <><strong>{large}</strong> of {sizes.length}</> : 'Type an amount, such as 10,000.'}</p>
      <div className="skyline" aria-hidden="true">
        {sizes.map((i, n) => <i key={i.id} title={`${i.id}, EUR ${euro(i.total)}`} className={n < large ? 'large' : ''} style={{ height: `${Math.max(1.2, i.total / most * 100)}%` }}/>)}
        {valid && limit <= most && <span style={{ bottom: `${limit / most * 100}%` }}/>}
      </div>
    </div>
  </div>
}
