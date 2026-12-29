import { useState } from 'react'

export default function Remove({ label = 'Remove', question, onYes }) {
  const [asking, setAsking] = useState(false)
  if (!asking) return <button className="quiet" onClick={() => setAsking(true)}>{label}</button>
  return <span className="sure" role="group" aria-label={question}><span>{question}</span>
    <button autoFocus onClick={onYes}>Yes, remove</button><button className="quiet" onClick={() => setAsking(false)}>Keep</button></span>
}
