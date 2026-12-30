import { useRef, useState } from 'react'

export default function Copy({ text, label }) {
  const [copied, setCopied] = useState(false)
  const box = useRef(null)
  const copy = () => navigator.clipboard.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000) },
    () => getSelection().selectAllChildren(box.current)) // Without permission to copy, at least select it.
  return <div className="copy"><p>{label}</p><pre ref={box} tabIndex={0} aria-label={label}>{text}</pre>
    <button type="button" className="quiet" onClick={copy} aria-live="polite">{copied ? 'Copied' : 'Copy'}</button></div>
}
