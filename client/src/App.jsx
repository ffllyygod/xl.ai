import { lazy, Suspense } from 'react'
import { BrowserRouter as Router, Routes, Route } from 'react-router-dom'
import Home from './Home'

const Demo = lazy(() => import('./Demo'))
const System = lazy(() => import('./System'))
const Account = lazy(() => import('./Account'))

export default function App() {
  return <Router>
    <Suspense fallback={<div style={{ minHeight: '100dvh', background: '#ece8f1' }}/>}>
      <Routes>
        <Route path="/demo" element={<Demo/>}/>
        <Route path="/workspace" element={<Account/>}/>
        <Route path="/system" element={<System/>}/>
        <Route path="*" element={<Home/>}/>
      </Routes>
    </Suspense>
  </Router>
}
