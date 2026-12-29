import { useRef, useState } from 'react'
import Remove from './Remove'

const EMPTY = { term: '', meaning: '' }

export default function Definitions({ definitions, onDefine, onRemove }) {
  const [draft, setDraft] = useState(EMPTY)
  const [problem, setProblem] = useState('')
  const [saving, setSaving] = useState(false)
  const first = useRef(null)
  const known = definitions.some(d => d.term.toLowerCase() === draft.term.trim().toLowerCase())
  const set = field => event => setDraft({ ...draft, [field]: event.target.value })
  const save = async event => {
    event.preventDefault()
    setSaving(true)
    try {
      await onDefine({ term: draft.term.trim(), meaning: draft.meaning.trim() })
      setDraft(EMPTY)
      setProblem('')
      first.current?.focus()
    } catch (error) {
      setProblem(error.message)
    }
    setSaving(false)
  }
  return <div className="files" tabIndex={0} role="region" aria-label="Definitions">
    <p className="lead">{onDefine ? 'Say what your company means by its own words. A definition is used whenever a question contains the term.' : 'What this company means by its own words. A definition is used whenever a question contains the term. You can write your own in a private workspace.'}</p>
    {onDefine && <form className="define" onSubmit={save}>
      <label>Term<input ref={first} value={draft.term} maxLength={60} placeholder="Net revenue" onChange={set('term')}/></label>
      <label>Meaning<textarea value={draft.meaning} maxLength={400} rows={2} placeholder="Revenue minus refunds, without tax" onChange={set('meaning')}/></label>
      <button className="add" disabled={saving || !draft.term.trim() || !draft.meaning.trim()}>{known ? 'Change definition' : 'Add definition'}</button>
    </form>}
    {problem && <p className="refused" role="alert">{problem}</p>}
    {definitions.length > 0 && <ul>{definitions.map(d => <li key={d.term}>
      <div className="name">{d.term}<small>{d.meaning}</small></div>
      {onDefine && <><button className="quiet" onClick={() => { setDraft({ term: d.term, meaning: d.meaning }); first.current?.focus() }}>Change</button>
        <Remove question="Remove this definition?" onYes={() => onRemove(d.id).catch(error => setProblem(error.message))}/></>}
    </li>)}</ul>}
  </div>
}
