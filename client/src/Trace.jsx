import { Link } from 'react-router-dom'
import { described, seconds, timeline, whole, WORKER } from './lib/trace'

export default function Trace({ trace, saved }) {
  const model = trace.calls[0]?.model
  return <div className="files trace" tabIndex={0} role="region" aria-label="How it was made">
    <p className="lead">{saved && 'When this answer was first made: '}{described(trace)}</p>
    <ol>{timeline(trace).map((step, i) => <li key={i}>
      <p><b>{step.label}</b><span>{WORKER[step.id]}</span><em>{seconds(step.seconds)}</em></p>
      <div className="axis" aria-hidden="true"><i className={WORKER[step.id] === 'Model' ? 'model' : ''} style={{ left: `${Math.min(99.4, step.left)}%`, width: `${step.width}%` }}/></div>
      {(step.input !== null || step.failed > 0) && <small>{[step.input !== null && `${whole(step.input)} tokens read, ${whole(step.output)} written`,
        step.failed > 0 && `${step.failed} ${step.failed === 1 ? 'attempt' : 'attempts'} failed`].filter(Boolean).join('. ')}</small>}
    </li>)}</ol>
    <p className="fine">{model && <>Model: {model}. </>}The server keeps these times and counts for 30 days, without the question or the answer. <Link to="/system">See how all demo questions went</Link></p>
  </div>
}
