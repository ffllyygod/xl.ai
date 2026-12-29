import { lazy, Suspense } from 'react'
import { BrowserRouter as Router, Routes, Route } from 'react-router-dom'
import Home from './Home'

const Workspace = lazy(() => import('./Workspace'))

export default function App() {
  return <Router>
    <Suspense fallback={<div style={{ minHeight: '100dvh', background: '#100e16' }}/>}>
      <Routes>
        <Route path="/demo" element={<Workspace/>}/>
        <Route path="*" element={<Home/>}/>
      </Routes>
    </Suspense>
  </Router>
}
