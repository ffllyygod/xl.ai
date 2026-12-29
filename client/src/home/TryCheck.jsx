import { useState } from 'react'
import { Checked } from '../Answer'
import { euro } from '../lib/field'

const columns = ['invoice_id', 'quantity', 'unit_price_eur', 'contract_rate_eur', 'overcharge_eur']
const row = ['INV-0077', 66, 251.28, 218.5, 2163.48]
const right = ['251.28', '218.50', '66', '2,163.48']
const swapped = ['251.28', '215.80', '66', '2,163.48']
const value = text => /^\s*-?[\d,]*\.?\d+\s*$/.test(text) ? Number(text.replace(/,/g, '')) : NaN

// The rule of the real check in one line: a figure must be among the rows. The app also accepts correct rounding.
export default function TryCheck() {
  const [said, setSaid] = useState(right)
  const found = said.map(text => row.indexOf(value(text)))
  const missing = said.filter((_, i) => found[i] < 0)
  const field = (i, name) => <input aria-label={name} aria-invalid={found[i] < 0} value={said[i]} inputMode="decimal" maxLength={9} style={{ width: `${Math.max(3, said[i].length) * .62 + .7}em` }}
    onChange={e => setSaid(said.map((s, k) => k === i ? e.target.value : s))}/>
  return <div className="trial">
    <div className="claim">
      <p>INV-0077 was billed at EUR {field(0, 'Billed price')}. The contract says EUR {field(1, 'Contract price')}. For {field(2, 'Quantity')} drums that is EUR {field(3, 'Difference')} too much.</p>
      <div className="acts">
        <button className="solid" onClick={() => setSaid(swapped)}>Swap two digits</button>
        {said.some((s, i) => s !== right[i]) && <button className="plain" onClick={() => setSaid(right)}>Put it back</button>}
      </div>
    </div>
    <div className="behind">
      <table>
        <caption>The row behind this answer</caption>
        <tbody>{columns.map((name, i) => <tr key={name} className={found.includes(i) ? 'found' : ''}><th scope="row">{name}</th><td>{i > 1 ? euro(row[i]) : row[i]}</td></tr>)}</tbody>
      </table>
      <div className="verdict answer" aria-live="polite"><Checked problems={missing.length ? [`${missing.map(m => m.trim() || 'An empty figure').join(' and ')} ${missing.length > 1 ? 'are' : 'is'} in none of the rows or pages.`] : []}/></div>
    </div>
  </div>
}
