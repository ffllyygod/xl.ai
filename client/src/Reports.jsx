import { useState } from 'react'
import { Play } from 'lucide-react'
import Remove from './Remove'

const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })

export default function Reports({ reports, busy, onRun, onRemove }) {
  const [problem, setProblem] = useState('')
  return <div className="files" tabIndex={0} role="region" aria-label="Reports">
    <p className="lead">A report keeps a question and its query. Replace a file with a newer one of the same name, run the report again, and it reads the new rows.</p>
    {problem && <p className="refused" role="alert">{problem}</p>}
    {reports.length ? <ul>{reports.map(report => <li key={report.id}>
      <div className="name">{report.title}<small>{report.files.join(', ')}{report.ran_at && ` (last run ${day.format(new Date(report.ran_at))})`}</small></div>
      <button className="run" disabled={busy} onClick={() => onRun(report)}><Play size={15} aria-hidden="true"/>Run<span className="spoken"> {report.title}</span></button>
      <Remove question="Remove this report?" onYes={() => onRemove(report.id).catch(error => setProblem(error.message))}/>
    </li>)}</ul> : <p>No reports yet. Ask a question, then choose “Save as report” below its answer.</p>}
  </div>
}
