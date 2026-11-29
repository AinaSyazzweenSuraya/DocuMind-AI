import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { API_TOKEN_KEY, apiRequest, http } from '../../services/api'
import AppLayout from './AppLayout'

function renderLayout() {
  return render(
    <MemoryRouter>
      <AppLayout />
    </MemoryRouter>,
  )
}

describe('token entry', () => {
  beforeEach(() => {
    sessionStorage.clear()
    localStorage.clear()
  })
  afterEach(cleanup)

  it('stores the token in sessionStorage only, and clears it', () => {
    renderLayout()
    fireEvent.click(screen.getByRole('button', { name: /api token/i }))
    fireEvent.change(screen.getByLabelText(/bearer token/i), { target: { value: 'secret-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(sessionStorage.getItem(API_TOKEN_KEY)).toBe('secret-1')
    expect(localStorage.length).toBe(0)
    expect(screen.queryByRole('dialog')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: /api token/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Clear token' }))
    expect(sessionStorage.getItem(API_TOKEN_KEY)).toBeNull()
    expect(localStorage.length).toBe(0)
  })

  it('shows the authentication-required message on a 401 and opens the dialog', async () => {
    renderLayout()
    const original = http.defaults.adapter
    http.defaults.adapter = async (config) => {
      const response = {
        data: { error: { code: 'AUTH_REQUIRED', message: 'Missing token' } },
        status: 401,
        statusText: 'Unauthorized',
        headers: {},
        config,
      }
      throw Object.assign(new Error('401'), { isAxiosError: true, response, config, code: 'ERR_BAD_REQUEST' })
    }
    try {
      await apiRequest({ method: 'GET', url: '/api/documents' }).catch(() => undefined)
    } finally {
      http.defaults.adapter = original
    }
    expect(await screen.findByText(/authentication required/i)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Enter token' }))
    expect(screen.getByRole('dialog')).toBeTruthy()
  })
})
