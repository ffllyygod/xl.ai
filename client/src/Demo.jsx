import { useCallback } from 'react'
import { Link } from 'react-router-dom'
import Workspace from './Workspace'

const pdf = (document, page) => `/api/demo/files/${document.name}#page=${page}`

export default function Demo() {
  const load = useCallback(() => fetch('/api/demo').then(r => r.ok ? r.json() : Promise.reject(r)), [])
  return <Workspace load={load} path="/api/ask" pdf={pdf} heading="Ask about these invoices and contracts"
    note="Demo with invented companies and figures" account={<Link className="fresh" to="/workspace">Use your own files</Link>}/>
}
