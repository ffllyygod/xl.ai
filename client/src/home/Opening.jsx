import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, RotateCcw } from 'lucide-react'
import Brand from '../Brand'
import { signedInBefore } from '../lib/visit'
import { still } from './useSeen'

// Rows 75 to 81 of the sample file. Row 78 is the finding.
const rows = [
  [75, 'INV-0074', 'Shipping carton', '1,200', '1.85'],
  [76, 'INV-0075', 'Pallet freight', '6', '64.00'],
  [77, 'INV-0076', 'Technician hour', '3', '78.00'],
  [78, 'INV-0077', 'Solvent drum', '66', '251.28'],
  [79, 'INV-0078', 'Pallet freight', '37', '64.00'],
  [80, 'INV-0079', 'Technician hour', '6', '78.00'],
  [81, 'INV-0080', 'Pallet freight', '28', '64.00'],
]
const FINISHED = 3
const BEATS = [500, 1250, 1900] // The sources fold in, the figures light up, the answer is there.

export default function Opening() {
  const [known] = useState(() => signedInBefore())
  const [beat, setBeat] = useState(() => still() ? FINISHED : 0)
  const [run, setRun] = useState(0)
  const [pointed, setPointed] = useState(null)
  const stage = useRef(null)
  const world = useRef(null)
  const lines = useRef({})

  useEffect(() => {
    if (still()) return
    const timers = BEATS.map((at, i) => setTimeout(() => setBeat(i + 1), at))
    return () => timers.forEach(clearTimeout)
  }, [run])

  // Each line runs from the edge of the answer to its source, also while the scene is moving.
  const draw = useCallback(() => {
    const box = stage.current?.getBoundingClientRect()
    if (!box) return
    const card = stage.current.querySelector('.reply').getBoundingClientRect()
    for (const name of ['cell', 'page']) {
      const source = stage.current.querySelector(`[data-source=${name}]`).getBoundingClientRect()
      const figure = stage.current.querySelector(`[data-figure=${name}]`).getBoundingClientRect()
      const middle = { x: source.left + source.width / 2, y: source.top + source.height / 2 }
      const above = source.bottom < card.top + 8, below = source.top > card.bottom - 8
      let from, to, turn
      if ((above || below) && name === 'page') { // Beside the line of text, not across the lines around it.
        const right = source.right + 46 < card.right
        const x = right ? source.right + 30 : source.left - 13
        from = [x, above ? card.top : card.bottom]
        to = [right ? source.right + 4 : source.left - 4, middle.y]
        turn = [[x, middle.y], [x, middle.y]]
      } else if (above || below) {
        from = [Math.min(Math.max(middle.x, card.left + 30), card.right - 30), above ? card.top : card.bottom]
        to = [middle.x, above ? source.bottom : source.top]
        turn = [[from[0], (from[1] + to[1]) / 2], [to[0], (from[1] + to[1]) / 2]]
      } else {
        const left = middle.x < card.left + card.width / 2
        from = [left ? card.left : card.right, figure.top + figure.height / 2]
        to = [left ? source.right : source.left, middle.y]
        turn = [[(from[0] + to[0]) / 2, from[1]], [(from[0] + to[0]) / 2, to[1]]]
      }
      const at = ([x, y]) => `${x - box.left} ${y - box.top}`
      lines.current[name]?.setAttribute('d', `M${at(from)} C${at(turn[0])} ${at(turn[1])} ${at(to)}`)
    }
  }, [])

  // Follow the scene for as long as it moves, then stop.
  const follow = useRef(0)
  const track = useCallback((time = 1300) => {
    const until = performance.now() + time
    cancelAnimationFrame(follow.current)
    const step = () => { draw(); if (performance.now() < until) follow.current = requestAnimationFrame(step) }
    step()
  }, [draw])
  useEffect(() => { track() }, [beat, pointed, track])
  useEffect(() => {
    const observer = new ResizeObserver(() => draw())
    observer.observe(stage.current)
    document.fonts?.ready.then(draw)
    return () => { observer.disconnect(); cancelAnimationFrame(follow.current) }
  }, [draw])

  const lean = event => {
    if (event.pointerType === 'touch' || still()) return
    const x = event.clientX / innerWidth - .5, y = event.clientY / innerHeight - .5
    world.current.style.transform = `rotateY(${x * 7}deg) rotateX(${y * -4}deg)`
    track(400)
  }
  const figure = (name, text) => <button data-figure={name} aria-pressed={pointed === name} title={name === 'cell' ? 'invoices.csv, cell G78' : 'contract-brightwater.pdf, page 2'}
    onPointerEnter={() => setPointed(name)} onPointerLeave={() => setPointed(null)} onFocus={() => setPointed(name)} onBlur={() => setPointed(null)}
    onClick={() => setPointed(name)}>{text}</button>

  return <section className="opening" onPointerMove={lean}>
    <header>
      <Brand href="#top"/>
      <nav aria-label="Page"><a href="#examples">Examples</a><a href="#check">The check</a><a href="#measured">Accuracy</a><a href="#questions">Questions</a></nav>
      <div className="doors">{known ? <><Link to="/demo">See the demo</Link><Link className="solid" to="/workspace">Your workspace</Link></> :
        <><Link to="/workspace">Sign in</Link><Link className="solid" to="/demo">Open the demo</Link></>}</div>
    </header>
    <div className="words">
      <h1>Ask across your spreadsheets and contracts</h1>
      <p>Every figure in the answer leads to the cell or page it came from.</p>
    </div>
    <div ref={stage} className={`stage beat-${beat}${pointed ? ` at-${pointed}` : ''}`}>
      <div ref={world} className="world">
        <figure className="plate cells">
          <figcaption>invoices.csv</figcaption>
          <table>
            <thead>
              <tr aria-hidden="true"><td/><td>A</td><td>C</td><td>F</td><td>G</td></tr>
              <tr><th scope="row">1</th><th scope="col">invoice_id</th><th scope="col">item</th><th scope="col">quantity</th><th scope="col">unit_price_eur</th></tr>
            </thead>
            <tbody>{rows.map(([line, ...cells]) => <tr key={line} className={line === 78 ? 'hit' : ''}><th scope="row">{line}</th>
              {cells.map((cell, i) => <td key={i} data-source={line === 78 && i === 3 ? 'cell' : undefined}>{cell}</td>)}</tr>)}</tbody>
          </table>
        </figure>
        <figure className="plate paper">
          <figcaption>contract-brightwater.pdf, page 2</figcaption>
          <blockquote>
            <b>4. Contract prices</b>
            <p>The following unit prices are fixed for the full term. The Supplier may not invoice a higher unit price without a signed amendment.</p>
            <p><span data-source="page">Solvent drum: EUR 218.50 per drum</span><br/>Adhesive tub: EUR 47.25 per tub</p>
            <b>5. Price corrections</b>
            <p>If an invoice exceeds a contract price, the Supplier credits the difference within 14 days of a written claim.</p>
          </blockquote>
        </figure>
        <article className="reply">
          <h2>Was INV-0077 billed at the contract price?</h2>
          <p>No. It was billed at {figure('cell', 'EUR 251.28')} per drum and the contract says <span className="whole">{figure('page', 'EUR 218.50')}.</span> For 66 drums that is <strong><span className="whole">EUR 2,163.48</span> too much</strong>.</p>
          <p className="fine"><Check size={18} aria-hidden="true"/>Every figure was found in the rows or pages.</p>
        </article>
      </div>
      <svg className="lines" aria-hidden="true">{['cell', 'page'].map(name =>
        <path key={name} ref={node => { lines.current[name] = node }} className={name} pathLength="1"/>)}</svg>
      {beat === FINISHED && !still() && <button className="again" onClick={() => { setBeat(0); setRun(run + 1) }}><RotateCcw size={16} aria-hidden="true"/>Play again</button>}
    </div>
  </section>
}
