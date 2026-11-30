import { Search } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { search } from '../../services/api'
import { ApiError } from '../../services/types'
import type { SearchMode, SearchResult } from '../../services/types'
import { LoadingSpinner } from '../LoadingSpinner'

const MODES: SearchMode[] = ['keyword', 'semantic', 'hybrid']
const SNIPPET_LENGTH = 240

export function describeSearchError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 422 || err.code === 'VALIDATION_ERROR') {
      return `Invalid search query. Enter a non-empty query that is not too long. ${err.message}`
    }
    if (err.status === 503 || err.code === 'SEARCH_UNAVAILABLE') {
      return `Search is unavailable right now. ${err.message}`
    }
    return err.message
  }
  return err instanceof Error ? err.message : 'Search failed.'
}

const snippet = (text: string) => (text.length > SNIPPET_LENGTH ? `${text.slice(0, SNIPPET_LENGTH)}…` : text)

export function SearchPanel() {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<SearchMode>('hybrid')
  const [loading, setLoading] = useState(false)
  const [results, setResults] = useState<SearchResult[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [guard, setGuard] = useState<string | null>(null)

  const run = async () => {
    const q = query.trim()
    if (!q) {
      setGuard('Enter a search query.')
      return
    }
    setGuard(null)
    setError(null)
    setLoading(true)
    try {
      setResults(await search({ query: q, mode }))
    } catch (e) {
      setResults(null)
      setError(describeSearchError(e))
    } finally {
      setLoading(false)
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    void run()
  }

  return (
    <section aria-label="Search documents" className="space-y-3">
      <h2 className="text-lg font-semibold">Search</h2>
      <form onSubmit={onSubmit} className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          aria-label="Search query"
          data-testid="search-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="min-w-0 flex-1 rounded border border-gray-300 px-3 py-2"
          placeholder="Search your documents"
        />
        <select
          aria-label="Search mode"
          data-testid="search-mode"
          value={mode}
          onChange={(e) => setMode(e.target.value as SearchMode)}
          className="rounded border border-gray-300 px-2 py-2"
        >
          {MODES.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
        <button
          type="submit"
          disabled={loading}
          className="flex items-center gap-1 rounded bg-blue-600 px-4 py-2 text-white hover:bg-blue-700 disabled:bg-blue-300"
        >
          <Search aria-hidden="true" className="h-4 w-4" />
          Search
        </button>
      </form>

      {guard && (
        <p data-testid="search-guard" role="alert" className="text-sm text-red-700">
          {guard}
        </p>
      )}
      {loading && <LoadingSpinner label="Searching" />}
      {error && (
        <div
          data-testid="search-error"
          role="alert"
          className="flex items-center justify-between gap-4 rounded border border-red-300 bg-red-50 px-4 py-2 text-red-800"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void run()}
            className="rounded border border-red-400 px-3 py-1 hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      )}
      {!loading && !error && results && results.length === 0 && (
        <p data-testid="search-empty" className="rounded border border-dashed border-gray-300 p-4 text-gray-600">
          No results found.
        </p>
      )}
      {!loading && results && results.length > 0 && (
        <ul data-testid="search-results" className="space-y-2">
          {results.map((r) => (
            <li
              key={`${r.document_id}-${r.page_number}-${r.chunk_index}`}
              data-testid="search-result"
              className="rounded border border-gray-200 p-3"
            >
              <Link to={`/documents/${encodeURIComponent(r.document_id)}`} className="font-medium text-blue-700 underline">
                {r.original_filename ?? r.document_id}
              </Link>
              <div className="text-xs text-gray-600">
                Page {r.page_number} · Chunk {r.chunk_index} · Score {r.score.toFixed(3)}
              </div>
              <p className="mt-1 text-sm text-gray-800">{snippet(r.chunk_text)}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
