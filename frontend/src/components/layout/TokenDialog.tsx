import { useState, type FormEvent } from 'react'
import { clearApiToken, getApiToken, setApiToken } from '../../services/api'

interface TokenDialogProps {
  open: boolean
  onClose: () => void
}

/** Settings dialog for the bearer token. The token lives in sessionStorage only. */
export default function TokenDialog({ open, onClose }: TokenDialogProps) {
  if (!open) return null
  return <TokenDialogBody onClose={onClose} />
}

function TokenDialogBody({ onClose }: { onClose: () => void }) {
  const [token, setToken] = useState(() => getApiToken() ?? '')

  function save(e: FormEvent) {
    e.preventDefault()
    setApiToken(token)
    onClose()
  }

  function clear() {
    clearApiToken()
    setToken('')
    onClose()
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
      <form
        role="dialog"
        aria-modal="true"
        aria-labelledby="token-dialog-title"
        onSubmit={save}
        className="w-96 rounded-lg bg-white p-6 shadow-xl"
      >
        <h2 id="token-dialog-title" className="mb-2 text-lg font-semibold">
          API token
        </h2>
        <p className="mb-4 text-sm text-slate-600">
          Stored in this browser tab's session only. It is cleared when the tab closes.
        </p>
        <label htmlFor="api-token-input" className="mb-1 block text-sm font-medium">
          Bearer token
        </label>
        <input
          id="api-token-input"
          type="password"
          autoComplete="off"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="mb-4 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
        />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={clear} className="rounded-md px-3 py-2 text-sm hover:bg-slate-100">
            Clear token
          </button>
          <button type="button" onClick={onClose} className="rounded-md px-3 py-2 text-sm hover:bg-slate-100">
            Cancel
          </button>
          <button type="submit" className="rounded-md bg-indigo-600 px-3 py-2 text-sm text-white hover:bg-indigo-700">
            Save
          </button>
        </div>
      </form>
    </div>
  )
}
