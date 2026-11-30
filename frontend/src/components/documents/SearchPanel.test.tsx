import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SearchPanel } from './SearchPanel'
import { search } from '../../services/api'
import { ApiError } from '../../services/types'

vi.mock('../../services/api', () => ({ search: vi.fn() }))
const mSearch = vi.mocked(search)

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

function go(query: string) {
  render(
    <MemoryRouter>
      <SearchPanel />
    </MemoryRouter>,
  )
  fireEvent.change(screen.getByTestId('search-input'), { target: { value: query } })
  fireEvent.click(screen.getByRole('button', { name: /search/i }))
}

describe('SearchPanel', () => {
  it('defaults to hybrid and sends the selected mode', async () => {
    mSearch.mockResolvedValue([])
    render(
      <MemoryRouter>
        <SearchPanel />
      </MemoryRouter>,
    )
    expect(screen.getByTestId('search-mode')).toHaveValue('hybrid')
    fireEvent.change(screen.getByTestId('search-mode'), { target: { value: 'keyword' } })
    fireEvent.change(screen.getByTestId('search-input'), { target: { value: ' invoice ' } })
    fireEvent.click(screen.getByRole('button', { name: /search/i }))
    await screen.findByTestId('search-empty')
    expect(mSearch).toHaveBeenCalledWith({ query: 'invoice', mode: 'keyword' })
  })

  it('shows results with link, page, chunk, score and snippet', async () => {
    mSearch.mockResolvedValue([
      { document_id: 'd1', original_filename: 'a.pdf', page_number: 3, chunk_index: 2, chunk_text: 'hello world', score: 0.5 },
    ])
    go('hello')
    const item = await screen.findByTestId('search-result')
    expect(item).toHaveTextContent('Page 3')
    expect(item).toHaveTextContent('Chunk 2')
    expect(item).toHaveTextContent('0.500')
    expect(item).toHaveTextContent('hello world')
    expect(screen.getByRole('link', { name: 'a.pdf' })).toHaveAttribute('href', '/documents/d1')
  })

  it('shows the empty state', async () => {
    mSearch.mockResolvedValue([])
    go('nothing')
    expect(await screen.findByTestId('search-empty')).toBeInTheDocument()
  })

  it('blocks an empty query client-side', () => {
    go('   ')
    expect(screen.getByTestId('search-guard')).toBeInTheDocument()
    expect(mSearch).not.toHaveBeenCalled()
  })

  it('shows 422 and 503 messages, and retries', async () => {
    mSearch.mockRejectedValueOnce(new ApiError('VALIDATION_ERROR', 'query too long', 422))
    go('x')
    expect(await screen.findByTestId('search-error')).toHaveTextContent('Invalid search query')
    mSearch.mockRejectedValueOnce(new ApiError('SEARCH_UNAVAILABLE', 'index down', 503))
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(screen.getByTestId('search-error')).toHaveTextContent('Search is unavailable'))
    mSearch.mockResolvedValueOnce([])
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('search-empty')).toBeInTheDocument()
  })
})
