import { useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import { AUTH_REQUIRED_EVENT } from '../../services/api'
import NavBar from './NavBar'
import TokenDialog from './TokenDialog'

export default function AppLayout() {
  const [dialogOpen, setDialogOpen] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)

  useEffect(() => {
    const onAuth = () => setAuthRequired(true)
    window.addEventListener(AUTH_REQUIRED_EVENT, onAuth)
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, onAuth)
  }, [])

  function closeDialog() {
    setDialogOpen(false)
    setAuthRequired(false)
  }

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <NavBar onOpenSettings={() => setDialogOpen(true)} />
      <main className="flex-1 p-8">
        {authRequired && (
          <div role="alert" className="mb-4 flex items-center justify-between rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <span>Authentication required. Enter your API token to continue.</span>
            <button
              type="button"
              onClick={() => setDialogOpen(true)}
              className="rounded-md bg-amber-600 px-3 py-1 text-white hover:bg-amber-700"
            >
              Enter token
            </button>
          </div>
        )}
        <Outlet />
      </main>
      <TokenDialog open={dialogOpen} onClose={closeDialog} />
    </div>
  )
}
