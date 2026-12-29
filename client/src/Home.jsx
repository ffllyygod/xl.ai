import { useRef, useState } from 'react'
import { ArrowUp, ArrowUpRight, Paperclip, X, Plus, Database, ArrowDown, LogOut } from 'lucide-react'
import { useAuth } from './context/AuthProvider'
import Terrain from './Terrain'
import './home.css'

function Brand() {
  return <a className="brand" href="#top"><svg width="34" height="32" viewBox="0 0 34 32" aria-hidden="true">
    {[9,19,28,19,9].map((h,i)=><rect key={i} x={2+6*i} y={(32-h)/2} width="4" height={h} rx="2" transform="rotate(19 16 16)" fill="currentColor"/>)}
  </svg>Insipredict</a>
}

const sample = {name:'Observations.csv',format:'csv',text:'Station,Temperature,Humidity\nNorth,18,54\nEast,22,62\nWest,20,61\nSouth,24,52'}
const faq = [
  ['Which files can I upload?', 'Use a UTF-8 CSV or TSV with a header row, or a TXT or Markdown document. The local limit is 2 MiB per file.'],
  ['What can I ask?', 'Try “Summarize this file”, “Average of Temperature”, “Count missing in City” or “Find Berlin”. Use the exact column name from your table.'],
  ['Where does my data go?', 'This local edition processes files in memory on this computer. It stores account and session records in SQLite. Reloading clears the selected file.'],
  ['Is a language model running?', 'The default local edition uses calculations and keyword search. Free-form answers require a separately configured local Ollama model.']
]

export default function Home() {
  const {isAuthenticated, login, register, logout, user} = useAuth()
  const dialog = useRef(null)
  const upload = useRef(null)
  const input = useRef(null)
  const [mode,setMode] = useState('login')
  const [error,setError] = useState('')
  const [authError,setAuthError] = useState('')
  const [file,setFile] = useState(null)
  const [question,setQuestion] = useState('')
  const [result,setResult] = useState(null)
  const [busy,setBusy] = useState(false)
  const pending = useRef(false)

  function openAuth(next, resume=false) {
    pending.current = resume
    setAuthError('')
    setMode(next)
    dialog.current.showModal()
  }

  async function authenticate(e) {
    e.preventDefault()
    const fields = new FormData(e.currentTarget)
    const email = fields.get('email').trim()
    const password = fields.get('password')
    setBusy(true)
    try {
      if(mode === 'signup') {
        const response = await register(fields.get('name'), '', email, password)
        if(response.requires_verification) throw new Error('Check your email to verify your account.')
      }
      await login(email,password)
      dialog.current.close()
      if(pending.current) await analyze()
    } catch(err) { setAuthError(err.message) }
    finally { setBusy(false) }
  }

  function select(source, prompt='') {
    setResult(null)
    setError('')
    setQuestion(prompt)
    setFile(source)
    input.current.focus()
  }

  async function attach(e) {
    const selected = e.target.files[0]
    e.target.value = ''
    if(!selected) return
    select(null,question)
    const format = selected.name.split('.').pop().toLowerCase()
    if(!['csv','tsv','txt','md'].includes(format) || selected.size > 2097152 || !selected.size)
      return setError('Choose a nonempty CSV, TSV, TXT or MD file up to 2 MiB.')
    try {
      const text = new TextDecoder('utf-8',{fatal:true}).decode(await selected.arrayBuffer())
      select({name:selected.name,format,text},question)
    } catch { setError('Could not read UTF-8 text from this file.') }
  }

  async function analyze() {
    if(!file) return upload.current.click()
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const response = await fetch('/api/analyze', {method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:file.text,format:file.format,question:question.trim() || 'Summarize this file'})})
      if(response.status === 401) return openAuth('login',true)
      const data = await response.json()
      if(!response.ok) throw new Error(data.error)
      setResult(data)
    } catch(err) {setError(err.message)}
    finally {setBusy(false)}
  }

  function submit(e) {
    e.preventDefault()
    if(!file) return upload.current.click()
    if(!isAuthenticated) return openAuth('login',true)
    analyze()
  }

  function trySample() {
    select(sample,'Average of Temperature')
    input.current.scrollIntoView({block:'center'})
  }

  return <main id="top" className="ip">
    <section className="sky">
      <Terrain/>
      <header>
        <Brand/>
        <nav><a href="#workflow">How it works</a><button onClick={trySample}>Try a sample</button><a href="#faq">FAQ</a></nav>
        {isAuthenticated ? <button className="pill" onClick={()=>{select(null);logout()}}>{user?.name} · Sign out <LogOut size={15}/></button> :
          <div className="actions"><button onClick={()=>openAuth('login')}>Sign in</button>
            <button className="pill" onClick={()=>openAuth('signup')}>Get started <ArrowUpRight size={16}/></button></div>}
      </header>
      <div className="intro">
        <h1>Talk to your <em>data.</em></h1>
        <p>Upload a file, ask a question and see where the answer comes from.</p>
        <form className="composer" onSubmit={submit}>
          <input hidden ref={upload} type="file" accept=".csv,.tsv,.md,.txt" onChange={attach}/>
          <input aria-label="Question" ref={input} placeholder="What would you like to know?" value={question} maxLength={500} onChange={e=>setQuestion(e.target.value)}/>
          <div className="tools">
            <button type="button" disabled={busy} onClick={()=>file ? select(null) : upload.current.click()}>
              {file ? <X size={16}/> : <Paperclip size={16}/>}<span>{file?.name || 'Add file'}</span>
            </button>
            {!file && <button type="button" onClick={trySample}><Database size={15}/>Try sample</button>}
            <button type="submit" className="send" disabled={busy} aria-label="Ask question"><ArrowUp size={22}/></button>
          </div>
        </form>
        <div aria-live="polite">
          {busy && !dialog.current?.open && <p>Working…</p>}
          {error && <p>{error}</p>}
          {result && <article><strong>{result.answer}</strong><p>{result.evidence}</p></article>}
        </div>
      </div>
      <a className="down" href="#workflow" aria-label="Explore Insipredict"><ArrowDown size={20}/></a>
    </section>
    <section className="below" id="workflow">
      <h2>From file to <em>finding.</em></h2>
      <div className="steps">
        <div><small>01 / Import</small><h3>Bring a file</h3><p>Choose a table or text document from your device. No manual setup or database connection required.</p></div>
        <div><small>02 / Ask</small><h3>Start with a question</h3><p>Count missing values, average a column or find a phrase in your notes.</p></div>
        <div><small>03 / Verify</small><h3>Check the source</h3><p>Inspect the column used in a calculation or read the matching lines in context.</p></div>
      </div>
      <button className="pill" onClick={trySample}>Try the sample file <ArrowUpRight size={16}/></button>
    </section>
    <section className="below" id="faq"><h2>Questions</h2>{faq.map(([q,a])=><details key={q}><summary>{q}<Plus size={19}/></summary><p>{a}</p></details>)}</section>
    <footer><Brand/><a href="#top">Back to top ↑</a></footer>
    <dialog ref={dialog} aria-labelledby="auth-title" onClose={e=>e.target.querySelector('form').reset()}>
      <form onSubmit={authenticate}>
        <button className="close" type="button" aria-label="Close" onClick={()=>dialog.current.close()}><X/></button>
        <h3 id="auth-title">{mode==='login'?'Sign in':'Create an account'}</h3>
        {mode==='signup' && <label>First name<input name="name" autoComplete="given-name" required maxLength={60}/></label>}
        <label>Email<input type="email" name="email" required autoComplete="email"/></label>
        <label>Password<input name="password" type="password" autoComplete={mode==='login'?'current-password':'new-password'} required minLength={8} maxLength={256} placeholder="At least 8 characters"/></label>
        <p role="alert">{authError}</p>
        <button disabled={busy} className="pill">{mode==='login'?'Sign in':'Create account'}</button>
        <button type="button" onClick={()=>{setAuthError('');setMode(mode==='login'?'signup':'login')}}>{mode==='login'?'Create an account':'Sign in instead'}</button>
      </form>
    </dialog>
  </main>
}
