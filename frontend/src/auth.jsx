import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, getToken, setToken } from './api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [firms, setFirms] = useState([])
  const [loading, setLoading] = useState(!!getToken())

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setUser(null)
      setFirms([])
      setLoading(false)
      return
    }
    try {
      const me = await api.get('/api/auth/me')
      setUser(me.user)
      setFirms(me.firms)
    } catch {
      setToken(null)
      setUser(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refresh()
    const onLogout = () => {
      setUser(null)
      setFirms([])
    }
    window.addEventListener('pd:logout', onLogout)
    return () => window.removeEventListener('pd:logout', onLogout)
  }, [refresh])

  const login = async (email, password) => {
    const r = await api.post('/api/auth/login', { email, password })
    setToken(r.token)
    setUser(r.user)
    setFirms(r.firms)
    return r
  }

  const register = async (full_name, email, password) => {
    const r = await api.post('/api/auth/register', { full_name, email, password })
    setToken(r.token)
    setUser(r.user)
    setFirms([])
    return r
  }

  const logout = async () => {
    try {
      await api.post('/api/auth/logout')
    } catch { /* already invalid */ }
    setToken(null)
    setUser(null)
    setFirms([])
  }

  return (
    <AuthContext.Provider value={{ user, firms, loading, login, register, logout, refresh }}>{children}</AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
