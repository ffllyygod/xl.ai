import { lazy, useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Workspace from './Workspace'
import { huntOf } from './lib/stocks'

const Account = lazy(() => import('./Account'))

const explore = async (table, view, signal) => {
  const response = await fetch('/api/stocks/explore', { method: 'POST', body: JSON.stringify({ table, view }), headers: { 'Content-Type': 'application/json' }, signal })
  const body = await response.json().catch(() => null)
  if (response.ok) return body
  throw new Error(typeof body?.detail === 'string' ? body.detail : 'This view could not be loaded.')
}

// Share prices that this site offers to everybody, without signing in. A site without them shows the page for your own.
export default function Stocks() {
  const [own, setOwn] = useState(false)
  useEffect(() => { document.title = 'Daily stock hunt, xl.ai'; return () => { document.title = 'xl.ai' } }, [])
  const load = useCallback(async () => {
    const response = await fetch('/api/stocks')
    if (response.status === 404) {
      setOwn(true)
      return new Promise(() => {}) // The other page takes over.
    }
    if (!response.ok) throw new Error('The share prices could not be loaded.')
    const { hunt, ...data } = await response.json()
    return { ...data, ...huntOf(hunt, true) }
  }, [])
  if (own) return <Account stocks/>
  return <Workspace load={load} path="/api/stocks/ask" explore={explore} heading="Daily stock hunt" opening="Reading how far the prices go back…"
    note="Daily prices of Indian shares" account={<Link className="fresh" to="/workspace">Use your own data</Link>}/>
}
