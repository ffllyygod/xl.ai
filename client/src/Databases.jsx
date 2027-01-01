import { useEffect, useRef, useState } from 'react'
import { Database, RefreshCw } from 'lucide-react'
import Copy from './Copy'
import Remove from './Remove'
import { about, addressOf, fullName, placeKey, READER, synced } from './lib/sources'

const EMPTY = { host: '', port: '5432', database: '', user: '', password: '' }
const when = at => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }).format(new Date(at))
const count = (n, one) => `${n} ${n === 1 ? one : `${one}s`}`

// A form that opens can lie below the visible part, so it comes into view.
function Form(props) {
  const box = useRef(null)
  useEffect(() => { box.current.scrollIntoView({ block: 'nearest' }) }, []) // In braces, because newer browsers return a promise here.
  return <form ref={box} className="define" {...props}/>
}

function Help() {
  return <details><summary>Where do I find this?</summary>
    <p>Your database host shows it, often under “Connect” or “Connection string”. With Supabase, take the address of the pooler. The database must accept
      connections from the internet, because xl.ai has no fixed address that you could allow.</p>
    <p>xl.ai only ever reads. To make sure of it on your side too, give it a login that can do nothing else:</p>
    <Copy label="Run this in your database" text={READER}/>
    <p>Then use <code>xlai_reader</code> and that password. To share less, name single tables or views after <code>GRANT SELECT ON</code>.</p>
  </details>
}

function Login({ onLook, busy, onCancel }) {
  const [parts, setParts] = useState(false)
  const [address, setAddress] = useState('')
  const [details, setDetails] = useState(EMPTY)
  const field = (key, label, more) => <label key={key}>{label}<input required value={details[key]} autoComplete="off" onChange={e => setDetails({ ...details, [key]: e.target.value })} {...more}/></label>
  return <Form onSubmit={e => { e.preventDefault(); onLook(parts ? addressOf(details) : address.trim(), parts ? details.database.trim() : '') }}>
    <h2>Connect a Postgres database</h2>
    {parts ? <div className="parts">{field('host', 'Host', { placeholder: 'db.example.com' })}{field('port', 'Port', { inputMode: 'numeric' })}{field('database', 'Database name')}
      {field('user', 'User')}{field('password', 'Password', { type: 'password', autoComplete: 'new-password' })}</div> :
      <label>Address of the database<input required type="password" autoComplete="new-password" spellCheck={false} value={address} placeholder="postgresql://user:password@host:5432/database" onChange={e => setAddress(e.target.value)}/>
        <small>Paste it as your database host shows it. It is hidden here because it contains the password.</small></label>}
    <button type="button" className="quiet" onClick={() => setParts(!parts)}>{parts ? 'Paste one address instead' : 'Enter host, user and password one by one'}</button>
    <Help/>
    <div className="row"><button className="add" disabled={busy}>{busy ? 'Connecting…' : 'Show its tables'}</button><button type="button" className="quiet" disabled={busy} onClick={onCancel}>Cancel</button></div>
  </Form>
}

function Trust({ host, busy, onTrust, onCancel }) {
  return <Form onSubmit={e => { e.preventDefault(); onTrust() }}>
    <h2>Is this your server?</h2>
    <p className="care"><strong>{host} could not prove its name with a public certificate.</strong> This is normal for some hosts, such as Supabase, which sign their own. But somebody between
      xl.ai and your database could also pretend to be it and read your data. Your password has not been sent yet.</p>
    <div className="row"><button className="add" disabled={busy}>{busy ? 'Connecting…' : 'I trust it, connect'}</button><button type="button" className="quiet" disabled={busy} onClick={onCancel}>Cancel</button></div>
  </Form>
}

function Tables({ seen, first, name: given, most, busy, onSave, onCancel }) {
  const [name, setName] = useState(given)
  const [words, setWords] = useState('')
  const [picked, setPicked] = useState(() => new Set(first))
  const shown = seen.tables.filter(t => fullName(t).toLowerCase().includes(words.trim().toLowerCase()))
    .sort((a, b) => first.includes(placeKey(b)) - first.includes(placeKey(a))) // Tables already in use come first.
  const toggle = key => setPicked(old => { const next = new Set(old); if (!next.delete(key)) next.add(key); return next })
  const free = shown.map(placeKey)
  const wanted = seen.tables.filter(t => picked.has(placeKey(t)))
  return <Form onSubmit={e => { e.preventDefault(); onSave(name.trim(), wanted.map(({ schema, name }) => ({ schema, name }))) }}>
    <h2>{first.length ? `Choose the tables of ${given}` : 'Choose the tables to ask about'}</h2>
    {seen.can_write && <p className="care"><strong>This login can also change data.</strong> xl.ai never does, but a login that can only read is safer. You can still continue.</p>}
    {!first.length && <label>Name to show<input value={name} required maxLength={60} onChange={e => setName(e.target.value)}/></label>}
    {seen.tables.length > 10 && <label>Find a table<input type="search" value={words} onChange={e => setWords(e.target.value)}/></label>}
    {seen.tables.length ? <fieldset><legend className="spoken">Tables</legend>
      <ul className="tables">{shown.map(table => { const key = placeKey(table)
        return <li key={key}><label><input type="checkbox" checked={picked.has(key)} onChange={() => toggle(key)}/><span>{fullName(table)}</span><small>{about(table)}</small></label></li> })}</ul></fieldset> :
      <p className="care">This login cannot read any table. Give it access first, then try again.</p>}
    {free.length > 1 && free.length <= most && <button type="button" className="quiet" onClick={() => setPicked(new Set(free.every(key => picked.has(key)) ? [] : [...picked, ...free]))}>
      {free.every(key => picked.has(key)) ? 'Choose none' : 'Choose all shown'}</button>}
    {seen.tables.some(t => t.rows > 100000) && <p>Large tables stay in your database. Each question reads only the columns and days it needs from them.</p>}
    {wanted.length > most && <p className="refused">Choose at most {most} tables.</p>}
    {first.length > 0 && <p>Saving deletes the conversations of this workspace, because they may quote tables that you leave out.</p>}
    <div className="row"><button className="add" disabled={busy || !wanted.length || wanted.length > most || !name.trim()}>{busy ? 'Reading them once…' : `${first.length ? 'Use' : 'Connect'} ${count(wanted.length, 'table')}`}</button>
      <button type="button" className="quiet" disabled={busy} onClick={onCancel}>Cancel</button></div>
  </Form>
}

export default function Databases({ connections, limits, admin, agreed, actions, opened, onShown }) {
  const [step, setStep] = useState(null) // null, or the form that is open: { seen, address, name } while choosing tables.
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [done, setDone] = useState([])
  const [syncing, setSyncing] = useState(null)
  const possible = admin && connections.length < limits.connections
  useEffect(() => {
    if (!opened) return
    if (possible) setStep(old => old ?? {})
    onShown()
  }, [opened, possible, onShown])
  if (!limits.connections && !connections.length) return <p className="databases">Connecting a database is switched off on this server.</p>
  const run = async action => {
    setBusy(true)
    setProblem('')
    setDone([])
    try { await action() } catch (error) { setProblem(error.message) }
    setBusy(false)
  }
  const cancel = () => { setStep(null); setProblem('') }
  const look = (address, name, trust = false) => run(async () => {
    const seen = await actions.look(address, trust)
    setStep(seen.unproven ? { unproven: seen.unproven, address, name } : { seen, address, trust, name: name || seen.database, first: [] })
  })
  const change = connection => run(async () => setStep({ id: connection.id, name: connection.name, seen: await actions.tablesOf(connection.id), first: connection.tables.map(placeKey) }))
  const save = (name, tables) => run(async () => {
    await (step.id ? actions.change(step.id, tables) : actions.connect({ name, address: step.address, trust: step.trust, tables }))
    setStep(null)
    setDone([`${name} is ready. Every question reads its tables as they are at that moment.`])
  })
  const sync = id => run(async () => {
    setSyncing(id)
    try { setDone(synced(await actions.sync(id))) } finally { setSyncing(null) }
  })
  return <section className="databases" aria-label="Databases">
    {connections.length > 0 && <ul>{connections.map(c => <li key={c.id}><Database size={18} aria-hidden="true"/>
      <div className="name">{c.name}<small>{c.tables.map(fullName).join(', ')}</small><small>{c.host}, read live for each question{c.can_write && '. This login could also change data'}</small>
        {c.synced && <small>Last synced {when(c.synced)}</small>}</div>
      {admin && <><button className="sync" disabled={busy} onClick={() => sync(c.id)}><RefreshCw size={15} aria-hidden="true"/>{syncing === c.id ? 'Syncing…' : 'Sync now'}</button>
        <button className="quiet" disabled={busy} onClick={() => change(c)}>Change tables</button>
        <Remove question="This also deletes all conversations and the reports that use it. Your database stays as it is." onYes={() => run(() => actions.remove(c.id))}/></>}
    </li>)}</ul>}
    <div aria-live="polite">{problem && <p className="refused">{problem}</p>}{done.length > 0 && <ul className="found">{done.map(line => <li key={line}>{line}</li>)}</ul>}</div>
    {step?.seen ? <Tables key={step.id ?? 'new'} {...step} most={limits.tables} busy={busy} onSave={save} onCancel={cancel}/> :
      step?.unproven ? <Trust host={step.unproven} busy={busy} onTrust={() => look(step.address, step.name, true)} onCancel={cancel}/> :
        step ? <Login onLook={look} busy={busy} onCancel={cancel}/> :
        !admin ? <p>Only an admin of your organization can connect a database.</p> :
          possible && <div className="offer"><button className="add" disabled={!agreed || busy} onClick={() => setStep({})}><Database size={18} aria-hidden="true"/>Connect a database</button>
            <p>{agreed ? 'Postgres. ' : 'Tick the box above first. '}xl.ai only reads the tables you choose and never changes anything.</p></div>}
  </section>
}
