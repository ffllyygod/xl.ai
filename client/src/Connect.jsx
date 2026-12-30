import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Remove from './Remove'
import { day, setup } from './lib/connect'

function Copy({ text, label }) {
  const [copied, setCopied] = useState(false)
  const box = useRef(null)
  const copy = () => navigator.clipboard.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000) },
    () => getSelection().selectAllChildren(box.current)) // Without permission to copy, at least select it.
  return <div className="copy"><p>{label}</p><pre ref={box} tabIndex={0} aria-label={label}>{text}</pre>
    <button className="quiet" onClick={copy} aria-live="polite">{copied ? 'Copied' : 'Copy'}</button></div>
}

const EXAMPLE = 'Which suppliers did we spend the most with? Use xl-ai and show the query.'

export default function Connect({ keys, admin, onCreate, onRemove }) {
  const [name, setName] = useState('')
  const [made, setMade] = useState(null)
  const [problem, setProblem] = useState('')
  const [saving, setSaving] = useState(false)
  const own = Boolean(onCreate)
  const { command, config } = setup(location.origin, own ? made?.key ?? 'YOUR_KEY' : null)
  const create = async event => {
    event.preventDefault()
    setSaving(true)
    try {
      setMade({ name: name.trim(), ...await onCreate(name.trim()) })
      setName('')
      setProblem('')
    } catch (error) {
      setProblem(error.message)
    }
    setSaving(false)
  }
  return <div className="files connect" tabIndex={0} role="region" aria-label="Connect an assistant">
    <p className="lead">Claude and other AI assistants can ask questions here through the Model Context Protocol (MCP). They can read the tables and
      documents and run queries, but change nothing. {own ? 'Each assistant needs a key.' : <>The demo needs no key. <Link to="/workspace">For your own files</Link>, you create one.</>}</p>
    {own && admin && <form className="define" onSubmit={create}>
      <label>Name of the assistant or computer<input value={name} maxLength={60} placeholder="Claude on my laptop" onChange={e => setName(e.target.value)}/></label>
      <button className="add" disabled={saving || !name.trim()}>Create key</button>
    </form>}
    {own && !admin && <p>Only an admin of your organization can create or remove keys.</p>}
    {problem && <p className="refused" role="alert">{problem}</p>}
    {made && <div className="notes" role="status"><p><strong>The key for {made.name} is in the texts below. Copy one now, because it is shown only once.</strong></p>
      <p>Whoever has the key can read this workspace. It works for 90 days.</p></div>}
    {(!own || made || keys.length > 0) && <><Copy label="Claude Code, in a terminal" text={command}/><Copy label="Other assistants, in their MCP settings" text={config}/>
      <Copy label="Then ask, for example" text={EXAMPLE}/></>}
    {own && keys.length > 0 && <ul>{keys.map(k => <li key={k.id}>
      <div className="name">{k.name}<small>{k.used_at ? `Last used on ${day(k.used_at)}` : 'Not used yet'}, made by {k.made_by}, works until {day(k.expires_at)}</small></div>
      {admin && <Remove question="This assistant loses access right away." onYes={() => onRemove(k.id).then(() => k.id === made?.id && setMade(null)).catch(error => setProblem(error.message))}/>}
    </li>)}</ul>}
  </div>
}
