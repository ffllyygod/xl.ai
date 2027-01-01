import { useEffect, useMemo, useRef, useState } from 'react'
import { formatNumber } from './lib/cells'
import { compact, ticks } from './lib/chart'

function Bars({ points, values, onCell }) {
  const low = Math.min(0, ...values)
  const span = Math.max(0, ...values) - low || 1
  const zero = -low / span * 100
  return <ol className="bars">{points.map((point, i) => {
    const size = Math.abs(values[i]) / span * 100
    const below = values[i] < 0
    const Bar = onCell ? 'button' : 'div' // Without a sheet beside it there is no cell to show.
    return <li key={point.row}><Bar className="bar" {...(onCell && { title: `Show the cell for ${point.text}`, onClick: () => onCell(point.row) })}>
      <span className="name">{point.text}</span>
      <span className="track">
        <i className={below ? 'below' : ''} style={{ left: `${below ? zero - size : zero}%`, width: `${size}%` }}/>
        <b style={{ left: `${zero + (below ? 0 : size)}%` }}>{formatNumber(point.value)}</b>
      </span>
    </Bar></li>
  })}</ol>
}

const SPACE = { top: 30, right: 22, bottom: 34, left: 62 }

function Line({ points, values, onCell, name }) {
  const box = useRef(null)
  const [size, setSize] = useState({ width: 640, height: 340 })
  const [at, setAt] = useState(null)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setSize({ width: Math.max(260, width), height: Math.max(230, Math.min(420, height)) })
    })
    observer.observe(box.current)
    return () => observer.disconnect()
  }, [])

  const { width, height } = size
  const low = Math.min(...values), high = Math.max(...values)
  // Start at zero unless the values only vary a little far away from it.
  const marks = ticks(low > 0 && low > high * .6 ? low : Math.min(0, low), Math.max(high, 0))
  const [bottom, top] = [marks[0], marks.at(-1)]
  const [begin, finish] = [points[0].at, points.at(-1).at]
  const x = i => SPACE.left + (points[i].at - begin) / (finish - begin || 1) * (width - SPACE.left - SPACE.right)
  const y = value => SPACE.top + (top - value) / (top - bottom || 1) * (height - SPACE.top - SPACE.bottom)
  const peak = values.indexOf(high)
  const every = Math.ceil(points.length / Math.max(2, Math.floor((width - SPACE.left - SPACE.right) / (points[0].text.length > 9 ? 124 : 92))))
  const largest = Math.max(Math.abs(bottom), Math.abs(top))

  const follow = event => {
    const place = event.clientX - box.current.getBoundingClientRect().left
    setAt(points.reduce((best, _, i) => Math.abs(x(i) - place) < Math.abs(x(best) - place) ? i : best, 0))
  }
  const press = event => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
    if (move) setAt(i => Math.min(points.length - 1, Math.max(0, i === null ? (move > 0 ? 0 : points.length - 1) : i + move)))
    else if (event.key === 'Enter' && at !== null) onCell?.(points[at].row)
    else return
    event.preventDefault()
  }
  // A line that comes from above would run through a label above its last point.
  const lift = i => i && i === points.length - 1 && values[i - 1] > values[i] && y(values[i]) + 24 < height - SPACE.bottom ? 24 : -13
  const side = i => x(i) > width - 90 ? 'end' : x(i) < SPACE.left + 40 ? 'start' : 'middle'

  return <div ref={box} className="line" tabIndex={0} role="group" aria-label={`${name}, ${points.length} points. Use the left and right arrow keys to read them.`}
    onPointerMove={follow} onPointerDown={follow} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)} onKeyDown={press} onClick={() => at !== null && onCell?.(points[at].row)}>
    <svg width={width} height={height} aria-hidden="true">
      {marks.map(mark => <g key={mark}><line className="rule" x1={SPACE.left} x2={width - SPACE.right} y1={y(mark)} y2={y(mark)}/>
        <text x={SPACE.left - 10} y={y(mark) + 4} textAnchor="end">{compact(mark, largest)}</text></g>)}
      {points.map((point, i) => i % every === 0 && <text key={point.row} x={x(i)} y={height - 10} textAnchor={i === 0 ? 'start' : side(i)}>{point.text}</text>)}
      {at !== null && <line className="cross" x1={x(at)} x2={x(at)} y1={SPACE.top} y2={height - SPACE.bottom}/>}
      <polyline points={points.map((_, i) => `${x(i)},${y(values[i])}`).join(' ')}/>
      {[...new Set([peak, points.length - 1, ...(at === null ? [] : [at])])].map(i => <circle key={i} cx={x(i)} cy={y(values[i])} r="5"/>)}
      {at === null && [...new Set([peak, points.length - 1])].map(i => <text key={i} className="value" x={x(i)} y={y(values[i]) + lift(i)} textAnchor={side(i)}>{formatNumber(points[i].value)}</text>)}
    </svg>
    {at !== null && <p className="tip" style={{ left: Math.min(width - 90, Math.max(90, x(at))), top: Math.max(0, y(values[at]) - 66) }}>
      <b>{formatNumber(points[at].value)}</b>{points[at].text}</p>}
    <p className="spoken" aria-live="polite">{at !== null && `${points[at].text}: ${formatNumber(points[at].value)}`}</p>
  </div>
}

export default function Chart({ chart, rows, onCell }) {
  const [chosen, setChosen] = useState(chart.first)
  const measure = chart.measures[chosen]
  const points = useMemo(() => chart.points.map(p => ({ ...p, value: rows[p.row][measure.column] })).filter(p => p.value !== null), [chart, rows, measure])
  const values = points.map(p => Number(p.value))
  const name = `${measure.name} by ${chart.label}`
  const Draw = chart.kind === 'line' && points.length > 1 ? Line : Bars
  return <figure className="chart" tabIndex={0} role="region" aria-label={`Chart: ${name}`}>
    <figcaption>{name}</figcaption>
    {chart.measures.length > 1 && <div className="measures" role="group" aria-label="Figure to draw">{chart.measures.map((m, i) =>
      <button key={m.column} aria-pressed={i === chosen} onClick={() => setChosen(i)}>{m.name}</button>)}</div>}
    {points.length ? <Draw points={points} values={values} name={name} onCell={onCell && (row => onCell({ row, column: measure.column }))}/> : <p>No values to draw.</p>}
  </figure>
}
