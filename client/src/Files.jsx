import { useEffect, useRef, useState } from 'react'
import { FileText, Plus, Table2 } from 'lucide-react'
import Databases from './Databases'
import Remove from './Remove'
import { fileSize } from './lib/cells'

const TYPES = '.csv,.tsv,.xlsx,.pdf,.txt,.md'

// What happened to the sheets of a workbook. A year of monthly sheets can say the same thing twelve times.
function Notes({ notes }) {
  if (notes.length < 4) return notes.map(note => <p key={note}>{note}</p>)
  return <details><summary>{notes.length} notes about its sheets</summary>{notes.map(note => <p key={note}>{note}</p>)}</details>
}

export default function Files({ id, files, limits, admin, agreed, onAgree, onAdd, onRemove, onRemoveAll, connections, databases, wanted, onShown }) {
  const [status, setStatus] = useState({ reading: null, problems: [], added: [] })
  const [over, setOver] = useState(false)
  const picker = useRef(null)
  const consent = useRef(null)
  const connecting = wanted?.what === 'database'
  // Nothing can be added before the box is ticked. A button that leads here points at it first and goes on once it is.
  const first = Boolean(wanted) && !agreed
  useEffect(() => {
    if (first) consent.current.focus()
    else if (wanted && !connecting) {
      picker.current.nextElementSibling.focus()
      onShown()
    }
  }, [wanted, first, connecting, onShown])
  const used = files.reduce((sum, f) => sum + f.size, 0)

  const add = async chosen => {
    if (!chosen.length || status.reading) return
    const problems = [], added = []
    for (const file of chosen) {
      setStatus({ reading: file.name, problems: [...problems], added: [...added] })
      try {
        if (file.size > limits.file_bytes) throw new Error(`Use a file of at most ${fileSize(limits.file_bytes)}.`)
        const { notes } = await onAdd(file)
        if (notes.length) added.push({ name: file.name, notes })
      } catch (error) {
        problems.push(`${file.name}: ${error.message}`)
      }
    }
    setStatus({ reading: null, problems, added })
  }
  const run = action => action().catch(error => setStatus({ reading: null, problems: [error.message], added: [] }))

  return <div className="files" tabIndex={0} role="region" aria-label="Your data">
    <div className="notice">
      <p><strong>This is a trial. Add only invented or public data.</strong> Column names, result rows and matching pages are sent to a language model
        through Vercel. Only model providers that agree not to keep this text or train on it are used.</p>
      <label className={first ? 'first' : ''}><input ref={consent} type="checkbox" checked={agreed} onChange={e => onAgree(e.target.checked)}/>My data is invented or public. Nothing in it is confidential, personal or about somebody’s finances</label>
      <p role="status">{first && 'Please tick this box to go on.'}</p>
    </div>
    <div className={`drop${over ? ' over' : ''}`} onDragOver={e => { e.preventDefault(); setOver(agreed) }} onDragLeave={() => setOver(false)}
      onDrop={e => { e.preventDefault(); setOver(false); if (agreed) add([...e.dataTransfer.files]) }}>
      <input ref={picker} type="file" multiple hidden accept={TYPES} aria-label="Choose files"
        onChange={e => { add([...e.target.files]); e.target.value = '' }}/>
      <button className="add" disabled={!agreed || Boolean(status.reading)} onClick={() => picker.current.click()}><Plus size={18} aria-hidden="true"/>Add files</button>
      <p>{agreed ? 'Or drop them here.' : 'Tick the box above first.'} CSV, Excel, PDF or text, up to {fileSize(limits.file_bytes)} each. An Excel file may have up to 60 visible sheets.</p>
    </div>
    <div aria-live="polite">
      {status.reading && <p className="reading">Reading {status.reading}…</p>}
      {status.problems.map(text => <p key={text} className="refused">{text}</p>)}
      {status.added.map(({ name, notes }) => <div key={name} className="notes"><p><strong>{name} was added.</strong></p><Notes notes={notes}/></div>)}
    </div>
    {files.length > 0 && <>
      <ul>{files.map(file => <li key={file.id}>
        {file.pages ? <FileText size={18} aria-hidden="true"/> : <Table2 size={18} aria-hidden="true"/>}
        <span className="name">{file.name}</span><span className="size">{fileSize(file.size)}</span>
        <Remove question="This also deletes all conversations and the reports that use it." onYes={() => run(() => onRemove(file.id))}/>
      </li>)}</ul>
      <div className="total"><p>{files.length} of {limits.files} files, {fileSize(used)} of {fileSize(limits.bytes)}</p>
        {admin && <Remove label="Remove everything" question="Delete all files, connections, conversations, reports and definitions?" onYes={() => run(onRemoveAll)}/>}</div>
    </>}
    <Databases connections={connections} limits={limits} admin={admin} agreed={agreed} actions={databases} opened={connecting && agreed} onShown={onShown}/>
    <p className="id">Workspace ID <code>{id}</code></p>
  </div>
}
