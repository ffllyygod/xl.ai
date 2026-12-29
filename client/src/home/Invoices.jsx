import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import invoices from '../lib/invoices.json'
import { euro, totals, views } from '../lib/field'
import Safely from './Safely'
import { useSeen } from './useSeen'

const Field = lazy(() => import('../Field'))
const over = invoices.filter(views.over.found)
const late = invoices.filter(views.late.found)
const ranking = totals(invoices)
const spent = ranking.reduce((sum, s) => sum + s.total, 0)
const overpaid = over.reduce((sum, i) => sum + Number(i.over), 0)

const looks = [
  { view: 'all', label: 'All invoices', finding: <><strong>{invoices.length} invoices</strong>, one block each. Taller means more expensive.</> },
  { view: 'over', label: 'Billed above contract', finding: <><strong>{over.length} of {invoices.length}</strong> were billed above contract, EUR {euro(overpaid)} too much.</> },
  { view: 'late', label: 'Paid late', finding: <><strong>{late.length} of {invoices.length}</strong> were paid more than 10 days late.</> },
  { view: 'spend', label: 'By supplier', finding: <><strong>{ranking[0].supplier}</strong> received EUR {euro(ranking[0].total)}, {(ranking[0].total / spent * 100).toFixed(0)}% of all spend.</> },
]

function describe(i) {
  if (Number(i.over) > 0) return `Billed ${euro(i.price)}, contract ${euro(i.rate)}`
  return i.late > 0 ? `EUR ${euro(i.total)}, paid ${i.late} ${i.late === 1 ? 'day' : 'days'} late` : `EUR ${euro(i.total)}`
}

// The same field without WebGL: one square per invoice.
function Flat({ view }) {
  const { found } = views[view]
  return <div className="flat" aria-hidden="true">{invoices.map(i => <i key={i.id} className={found(i, ranking[0].supplier) ? 'found' : ''}/>)}</div>
}

function supports3d() {
  try { return Boolean(document.createElement('canvas').getContext('webgl2')) } catch { return false }
}

function usePortrait() {
  const [portrait, setPortrait] = useState(() => matchMedia('(max-width: 700px)').matches)
  useEffect(() => {
    const query = matchMedia('(max-width: 700px)')
    const change = () => setPortrait(query.matches)
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  return portrait
}

export default function Invoices() {
  const [view, setView] = useState('all')
  const [touched, setTouched] = useState(false)
  const [pointed, setPointed] = useState(null)
  const [near, load] = useSeen(0, '600px')
  const [stage, seen] = useSeen(.5)
  const [deep] = useState(supports3d)
  const label = useRef(null)
  const portrait = usePortrait()

  // Everything stands there for a moment, then the first question is answered by itself.
  useEffect(() => {
    if (!seen || touched) return
    const timer = setTimeout(() => setView('over'), 1400)
    return () => clearTimeout(timer)
  }, [seen, touched])

  const point = (index, event) => {
    setPointed(index)
    if (event && label.current) {
      const box = label.current.parentElement.getBoundingClientRect()
      const x = Math.min(Math.max(event.clientX - box.left, 120), box.width - 120)
      label.current.style.transform = `translate(${x}px, ${event.clientY - box.top}px)`
    }
  }
  const invoice = pointed === null ? null : invoices[pointed]
  return <div ref={near} className="heap">
    <div ref={stage} className="field">
      {deep && load ? <Safely fallback={<Flat view={view}/>}><Suspense fallback={null}>
        <Field invoices={invoices} view={view} portrait={portrait} pointed={pointed} onPoint={point}/>
      </Suspense></Safely> : !deep && <Flat view={view}/>}
      <div ref={label} className="label" hidden={!invoice} aria-hidden="true">
        {invoice && <p><strong>{invoice.id}</strong> {invoice.supplier}<br/>{describe(invoice)}</p>}
      </div>
    </div>
    <p className="finding" aria-live="polite">{looks.find(l => l.view === view).finding}</p>
    <div className="picks" role="group" aria-label="What to look for">{looks.map(l =>
      <button key={l.view} aria-pressed={view === l.view} onClick={() => { setTouched(true); setView(l.view) }}>{l.label}</button>)}</div>
  </div>
}
