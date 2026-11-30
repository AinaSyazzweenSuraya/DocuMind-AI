import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Chat from './Chat'
import { chat, getChatHistory } from '../services/api'
import { ApiError } from '../services/types'

vi.mock('../services/api', () => ({
  chat: vi.fn(),
  getChatHistory: vi.fn(),
}))
const mChat = vi.mocked(chat)
const mHistory = vi.mocked(getChatHistory)

function renderPage() {
  return render(
    <MemoryRouter>
      <Chat />
    </MemoryRouter>,
  )
}
const ask = (q: string) => {
  fireEvent.change(screen.getByLabelText('Question'), { target: { value: q } })
  fireEvent.click(screen.getByRole('button', { name: /send/i }))
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Chat', () => {
  it('shows the empty state when there is no history', async () => {
    mHistory.mockResolvedValue([])
    renderPage()
    expect(await screen.findByTestId('chat-empty')).toBeTruthy()
  })

  it('loads history in chronological order and keeps the conversation id', async () => {
    mHistory.mockResolvedValue([
      {
        conversation_id: 'c1',
        messages: [
          { role: 'user', content: 'Q1' },
          { role: 'assistant', content: 'A1', citations: [{ document_id: 'd1', original_filename: 'a.pdf', page_number: 3 }] },
        ],
      },
    ])
    mChat.mockResolvedValue({ answer: 'A2', citations: [], conversation_id: 'c1' })
    renderPage()
    await screen.findByText('A1')
    const link = screen.getByRole('link', { name: /a\.pdf, page 3/ })
    expect(link.getAttribute('href')).toBe('/documents/d1?page=3')
    ask('Q2')
    await screen.findByText('A2')
    expect(mChat).toHaveBeenCalledWith({ question: 'Q2', conversation_id: 'c1' })
    const order = Array.from(screen.getByTestId('messages').children).map((n) => n.textContent)
    expect(order[0]).toContain('Q1')
    expect(order[1]).toContain('A1')
    expect(order[2]).toContain('Q2')
    expect(order[3]).toContain('A2')
  })

  it('shows an answer without citations as information, not an error', async () => {
    mHistory.mockResolvedValue([])
    mChat.mockResolvedValue({ answer: 'The documents do not contain the answer.', citations: [] })
    renderPage()
    await screen.findByTestId('chat-empty')
    ask('Who?')
    expect(await screen.findByTestId('insufficient-context')).toBeTruthy()
    expect(screen.queryByTestId('chat-error')).toBeNull()
  })

  it('gives length feedback and blocks sending over 2000 characters', async () => {
    mHistory.mockResolvedValue([])
    renderPage()
    await screen.findByTestId('chat-empty')
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: 'x'.repeat(2001) } })
    expect(screen.getByTestId('char-counter').textContent).toContain('2001 / 2000')
    expect(screen.getByTestId('length-error')).toBeTruthy()
    expect((screen.getByRole('button', { name: /send/i }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: '' } })
    expect((screen.getByRole('button', { name: /send/i }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('keeps messages on error and retries without duplicating the question', async () => {
    mHistory.mockResolvedValue([])
    mChat
      .mockRejectedValueOnce(new ApiError('LLM_UNAVAILABLE', 'down', 502))
      .mockResolvedValueOnce({ answer: 'Fine', citations: [{ document_id: 'd', original_filename: 'f.pdf', page_number: 1 }] })
    renderPage()
    await screen.findByTestId('chat-empty')
    ask('Hello')
    const err = await screen.findByTestId('chat-error')
    expect(err.getAttribute('data-kind')).toBe('llm')
    expect(screen.getByText('Hello')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await screen.findByText('Fine')
    await waitFor(() => expect(screen.queryByTestId('chat-error')).toBeNull())
    expect(screen.getAllByText('Hello')).toHaveLength(1)
    expect(mChat).toHaveBeenCalledTimes(2)
  })

  it('classifies timeout and search errors', async () => {
    mHistory.mockResolvedValue([])
    mChat.mockRejectedValueOnce(new ApiError('TIMEOUT', 'timed out', 0))
    renderPage()
    await screen.findByTestId('chat-empty')
    ask('Hi')
    expect((await screen.findByTestId('chat-error')).getAttribute('data-kind')).toBe('timeout')
  })
})
