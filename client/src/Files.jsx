import { useRef, useState } from 'react'
import { FileText, Plus, Table2 } from 'lucide-react'
import { fileSize } from './lib/cells'

const TYPES = '.csv,.tsv,.xlsx,.pdf,.txt,.md'

function Remove({ label, question, onYes }) {
  const [asking, setAsking] = useState(false)
  if (!asking) return <button className="quiet" onClick={() => setAsking(true)}>{label}</button>
  return <span className="sure" role="group" aria-label={question}><span>{question}</span>
    <button autoFocus onClick={onYes}>Yes, remove</button><button className="quiet" onClick={() => setAsking(false)}>Keep</button></span>
}

export default function Files({ files, limits, admin, agreed, onAgree, onAdd, onRemove, onRemoveAll }) {
  const [status, setStatus] = useState({ reading: null, problems: [] })
  const [over, setOver] = useState(false)
  const picker = useRef(null)
  const used = files.reduce((sum, f) => sum + f.size, 0)

  const add = async chosen => {
    if (!chosen.length || status.reading) return
    const problems = []
    for (const file of chosen) {
      setStatus({ reading: file.name, problems: [...problems] })
      try {
        if (file.size > limits.file_bytes) throw new Error(`Use a file of at most ${fileSize(limits.file_bytes)}.`)
        await onAdd(file)
      } catch (error) {
        problems.push(`${file.name}: ${error.message}`)
      }
    }
    setStatus({ reading: null, problems })
  }
  const run = action => action().catch(error => setStatus({ reading: null, problems: [error.message] }))

  return <div className="files" tabIndex={0} role="region" aria-label="Your files">
    <div className="notice">
      <p><strong>This is a trial. Add only invented or public files.</strong> Column names, result rows and matching pages are sent to a language model
        hosted by NVIDIA, which may use them to improve its products.</p>
      <label><input type="checkbox" checked={agreed} onChange={e => onAgree(e.target.checked)}/>My files contain no confidential, personal or real financial data</label>
    </div>
    <div className={`drop${over ? ' over' : ''}`} onDragOver={e => { e.preventDefault(); setOver(agreed) }} onDragLeave={() => setOver(false)}
      onDrop={e => { e.preventDefault(); setOver(false); if (agreed) add([...e.dataTransfer.files]) }}>
      <input ref={picker} type="file" multiple hidden accept={TYPES} aria-label="Choose files"
        onChange={e => { add([...e.target.files]); e.target.value = '' }}/>
      <button className="add" disabled={!agreed || Boolean(status.reading)} onClick={() => picker.current.click()}><Plus size={18} aria-hidden="true"/>Add files</button>
      <p>{agreed ? 'Or drop them here.' : 'Tick the box above first.'} CSV, Excel, PDF or text, up to {fileSize(limits.file_bytes)} each. The first row of a table must hold the column names.</p>
    </div>
    <div aria-live="polite">
      {status.reading && <p className="reading">Reading {status.reading}…</p>}
      {status.problems.map(text => <p key={text} className="refused">{text}</p>)}
    </div>
    {files.length > 0 && <>
      <ul>{files.map(file => <li key={file.id}>
        {file.pages ? <FileText size={18} aria-hidden="true"/> : <Table2 size={18} aria-hidden="true"/>}
        <span className="name">{file.name}</span><span className="size">{fileSize(file.size)}</span>
        <Remove label="Remove" question="This also deletes all conversations." onYes={() => run(() => onRemove(file.id))}/>
      </li>)}</ul>
      <div className="total"><p>{files.length} of {limits.files} files, {fileSize(used)} of {fileSize(limits.bytes)}</p>
        {admin && <Remove label="Remove everything" question="Delete all files and conversations?" onYes={() => run(onRemoveAll)}/>}</div>
    </>}
  </div>
}
