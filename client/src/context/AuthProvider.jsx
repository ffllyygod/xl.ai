import { createContext, useCallback, useContext, useEffect, useState } from 'react'

const AuthContext = createContext(null)

async function post(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body ?? {}),
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'Request failed')
  return data
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)

  useEffect(() => {
    fetch('/auth/check_login')
      .then(response => response.ok ? response.json() : { user: null })
      .then(data => setUser(data.user && { name: data.user.first_name }))
      .catch(() => setUser(null))
  }, [])

  const login = useCallback(async (email, password) => {
    const data = await post('/auth/login', { email, password })
    setUser({ name: data.first_name })
  }, [])

  const register = useCallback((firstName, email, password) =>
    post('/auth/signup', { firstName, email, password }), [])

  const logout = useCallback(async () => {
    try { await post('/auth/logout') } finally { setUser(null) }
  }, [])

  return <AuthContext.Provider value={{ user, isAuthenticated: Boolean(user), login, register, logout }}>
    {children}
  </AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export const useAuth = () => useContext(AuthContext)
