import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import Layout from './components/Layout'
import { Spinner } from './components/ui'
import './index.css'
import { Login, Register } from './pages/Auth'
import Chat from './pages/Chat'
import DocumentDetail from './pages/DocumentDetail'
import Documents from './pages/Documents'
import FirmHome from './pages/FirmHome'
import Members from './pages/Members'
import Onboarding from './pages/Onboarding'

function RequireAuth({ children }) {
  const { user, loading } = useAuth()
  if (loading) return <Spinner />
  return user ? children : <Navigate to="/login" replace />
}

function Home() {
  const { firms } = useAuth()
  return <Navigate to={firms.length ? `/firms/${firms[0].id}` : '/onboarding'} replace />
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route element={<RequireAuth><Layout /></RequireAuth>}>
            <Route path="/" element={<Home />} />
            <Route path="/onboarding" element={<Onboarding />} />
            <Route path="/firms/:firmId" element={<FirmHome />} />
            <Route path="/firms/:firmId/members" element={<Members />} />
            <Route path="/w/:workspaceId/documents" element={<Documents />} />
            <Route path="/w/:workspaceId/documents/:docId" element={<DocumentDetail />} />
            <Route path="/w/:workspaceId/chat" element={<Chat />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </React.StrictMode>,
)
