import { useCallback } from 'react'
import { Link } from 'react-router-dom'
import Workspace from './Workspace'

const explore = async (table, view, signal) => {
  const response = await fetch('/api/demo/explore', { method: 'POST', body: JSON.stringify({ table, view }), headers: { 'Content-Type': 'application/json' }, signal })
  const body = await response.json().catch(() => null)
  if (response.ok) return body
  throw new Error(typeof body?.detail === 'string' ? body.detail : 'This view could not be loaded.')
}
const pdf = (document, page) => `/api/demo/files/${document.name}#page=${page}`

export default function Demo() {
  const load = useCallback(() => fetch('/api/demo').then(r => r.ok ? r.json() : Promise.reject(r)), [])
  return <Workspace load={load} path="/api/ask" pdf={pdf} explore={explore} heading="Ask about these invoices and contracts"
    note="Demo with invented companies and figures" account={<Link className="fresh" to="/workspace">Use your own files</Link>}/>
}
