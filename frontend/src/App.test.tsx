import { cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import App from './App'

afterEach(cleanup)

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
}

describe('App routing', () => {
  const pages: [string, string][] = [
    ['/', 'Dashboard'],
    ['/documents', 'Documents'],
    ['/review', 'Review Center'],
    ['/chat', 'Chat'],
  ]

  it.each(pages)('shows the nav and page title at %s', (path, title) => {
    renderAt(path)
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    for (const name of ['Dashboard', 'Documents', 'Review', 'Chat']) {
      expect(within(nav).getByRole('link', { name })).toBeInTheDocument()
    }
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument()
  })

  it('renders the document details page (loading state) at /documents/42', () => {
    renderAt('/documents/42')
    expect(screen.getByRole('navigation', { name: 'Main navigation' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Loading document')
  })

  it('redirects unknown routes to the dashboard', () => {
    renderAt('/nope/nothing')
    expect(screen.getByRole('heading', { level: 1, name: 'Dashboard' })).toBeInTheDocument()
  })

  it('has no nav link to a document details route', () => {
    renderAt('/')
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    for (const a of within(nav).getAllByRole('link')) {
      expect(a.getAttribute('href')).not.toMatch(/^\/documents\/.+/)
    }
  })

  it('marks the current link as active', () => {
    renderAt('/documents/7')
    expect(screen.getByRole('link', { name: 'Documents' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Dashboard' })).not.toHaveAttribute('aria-current')
  })
})
