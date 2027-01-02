import { Link } from 'react-router-dom'
import { called, cheaper, described, money, seconds, timeline, whole, WORKER } from './lib/trace'

// What one table gave to the query: how many of its rows left the database, and from which columns.
function Fetched({ table, columns, rows, of, measures }) {
  const inside = of !== undefined
  return <div className="fetched">
    <p><b>{table}</b> {inside ? `${whole(rows)} ${measures ? 'rows, one for each share,' : 'rows'} came out of about ${whole(of)}` : `all ${whole(rows)} rows`}</p>
    {measures && <p>{inside ? 'The database itself' : 'Tested code'} calculated averages, highs and changes from these columns. The model did not.</p>}
    <ul aria-label={`Columns read from ${table}`}>{columns.map(name => <li key={name}>{name}</li>)}</ul>
  </div>
}

function Ran({ sql, result }) {
  const { database, query } = result.seconds ?? {}
  return <div className="ran">
    <pre tabIndex={0} aria-label="The query that the model wrote">{sql}</pre>
    {result.fetched?.map(table => <Fetched key={table.table} {...table}/>)}
    <p>{[database !== undefined && `Reading from the database took ${seconds(database)}`, query !== undefined && `${database === undefined ? 'The query' : 'the query itself'} took ${seconds(query)}`].filter(Boolean).join(', ')}{query !== undefined && '. '}
      It returned {whole(result.rows.length)} {result.rows.length === 1 ? 'row' : 'rows'}, and only {result.rows.length === 1 ? 'this row' : result.rows.length > 50 ? 'the first 50' : 'these'} went to the model.</p>
  </div>
}

export default function Trace({ trace, saved, sql, result }) {
  // Checking a query and reading for it are two steps, but the first one is over at once.
  const steps = timeline(trace).filter((step, i, all) => step.id !== 'query' || all[i + 1]?.id !== 'query'), last = steps.findLastIndex(step => step.id === 'query')
  return <div className="files trace" tabIndex={0} role="region" aria-label="How it was made">
    {saved && <p className="lead">This time it cost $0, because nothing has changed since the same question was answered. The first time:</p>}
    <dl className="bill">
      <div><dt>Time</dt><dd>{seconds(trace.seconds)}</dd></div>
      {trace.cost != null && <div><dt>Price</dt><dd>{money(trace.cost)}</dd></div>}
      {cheaper(trace) && <div><dt>List price</dt><dd>{money(trace.list)}</dd></div>}
      {trace.calls.length > 0 && <div><dt>Model</dt><dd>{called(trace).join(', ')}</dd></div>}
    </dl>
    <p>{described(trace)}{trace.cost > 0 && ` 1,000 answers like this one cost ${money(trace.cost * 1000)}${cheaper(trace) ? `, or ${money(trace.list * 1000)} at the list price` : ''}.`}</p>
    <ol>{steps.map((step, i) => <li key={i}>
      <p><b>{step.label}</b><span>{i === last && result?.seconds?.database !== undefined ? 'Your database, then DuckDB' : WORKER[step.id]}</span><em>{step.cost !== null && `${money(step.cost)}, `}{seconds(step.seconds)}</em></p>
      <div className="axis" aria-hidden="true"><i className={WORKER[step.id] === 'Model' ? 'model' : ''} style={{ left: `${Math.min(99.4, step.left)}%`, width: `${step.width}%` }}/></div>
      {(step.input !== null || step.failed > 0) && <small>{[step.input !== null && `${whole(step.input)} tokens read${step.cached ? `, ${whole(step.cached)} of them from the cache at a lower price` : ''}, ${whole(step.output)} written`,
        step.failed > 0 && `${step.failed} ${step.failed === 1 ? 'attempt' : 'attempts'} failed`].filter(Boolean).join('. ')}</small>}
      {i === last && sql && result && <Ran sql={sql} result={result}/>}
    </li>)}</ol>
    <p className="fine">{trace.cost != null && 'The price is what the model gateway charged for these calls. Servers and databases are not in it. '}{cheaper(trace) && 'It is below the list price because a monthly plan, the Vercel Token Pass, pays for the model. '}The server keeps times, tokens and prices for 30 days, without the question or the answer. <Link to="/system">See how all demo questions went</Link></p>
  </div>
}
