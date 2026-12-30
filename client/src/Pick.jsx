import { useEffect, useId, useRef, useState } from 'react'
import { ChevronDown, FileText, Table2 } from 'lucide-react'
import { chosen, groups, summary, without } from './lib/sources'

// A checkbox for several sources. It shows a dash while only some of them are chosen.
function Group({ name, items, left, onChange }) {
  const box = useRef(null)
  const used = items.filter(s => !left.has(s.id)).length
  useEffect(() => { box.current.indeterminate = used > 0 && used < items.length }, [used, items.length])
  const ids = items.map(s => s.id)
  return <label className="group"><input ref={box} type="checkbox" checked={used === items.length}
    onChange={() => onChange(used === items.length ? new Set([...left, ...ids]) : without(left, ids))}/>{name}</label>
}

export default function Pick({ sources, left, onChange, note }) {
  const [open, setOpen] = useState(false)
  const [words, setWords] = useState('')
  const id = useId()
  const box = useRef(null)
  const opener = useRef(null)
  useEffect(() => {
    if (!open) return
    const outside = event => { if (!box.current.contains(event.target)) setOpen(false) }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])
  const close = () => { setOpen(false); opener.current.focus() }
  const all = sources.map(s => s.id)
  const none = !chosen(sources, left).length
  const found = groups(sources, words)
  return <div className="pick" ref={box} onKeyDown={e => { if (e.key === 'Escape' && open) { e.stopPropagation(); close() } }}>
    <button ref={opener} type="button" className={none ? 'none' : ''} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
      <span>Answer from: <b>{summary(sources, left)}</b></span><ChevronDown size={16} aria-hidden="true"/></button>
    <small aria-live="polite">{note}</small>
    {open && <div id={id} className="choices" role="group" aria-label="Sources for the answer">
      <div className="top"><p>Answer from</p>
        <button type="button" onClick={() => onChange(new Set())}>All</button>
        <button type="button" onClick={() => onChange(new Set(all))}>None</button></div>
      {sources.length > 8 && <input type="search" aria-label="Find a source" placeholder="Find a source" value={words} onChange={e => setWords(e.target.value)}/>}
      <div className="list">
        {found.map(group => <section key={group.name}><Group {...group} left={left} onChange={onChange}/>
          <ul>{group.items.map(source => <li key={source.id}>
            <label><input type="checkbox" checked={!left.has(source.id)} onChange={e => onChange(e.target.checked ? without(left, [source.id]) : new Set([...left, source.id]))}/>
              {source.kind === 'document' ? <FileText size={16} aria-hidden="true"/> : <Table2 size={16} aria-hidden="true"/>}<span>{source.name}</span></label>
            <button type="button" aria-label={`Only ${source.name}`} onClick={() => onChange(new Set(all.filter(other => other !== source.id)))}>Only this</button>
          </li>)}</ul></section>)}
        {!found.length && <p className="empty">No source has this name.</p>}
      </div>
      <div className="end"><p aria-live="polite">{none ? 'Choose at least one.' : `${chosen(sources, left).length} of ${sources.length} chosen`}</p><button type="button" className="done" onClick={close}>Done</button></div>
    </div>}
  </div>
}
