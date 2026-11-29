import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { getChatTimeoutMs, getPollIntervalMs, getRequestTimeoutMs } from './config'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

describe('getPollIntervalMs', () => {
  it('defaults to 2000 without a warning when unset', () => {
    vi.stubEnv('VITE_POLL_INTERVAL_MS', undefined as unknown as string)
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    expect(getPollIntervalMs()).toBe(2000)
    expect(warn).not.toHaveBeenCalled()
  })

  it('accepts a valid override', () => {
    vi.stubEnv('VITE_POLL_INTERVAL_MS', '5000')
    expect(getPollIntervalMs()).toBe(5000)
  })

  it.each(['abc', '0', '-5', ''])('falls back to 2000 and warns for %j', (value) => {
    vi.stubEnv('VITE_POLL_INTERVAL_MS', value)
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    expect(getPollIntervalMs()).toBe(2000)
    expect(warn).toHaveBeenCalledTimes(1)
    expect(String(warn.mock.calls[0][0])).toContain('VITE_POLL_INTERVAL_MS')
  })
})

describe('timeouts', () => {
  it('have defaults of 30000 and 70000', () => {
    vi.stubEnv('VITE_REQUEST_TIMEOUT_MS', undefined as unknown as string)
    vi.stubEnv('VITE_CHAT_TIMEOUT_MS', undefined as unknown as string)
    expect(getRequestTimeoutMs()).toBe(30000)
    expect(getChatTimeoutMs()).toBe(70000)
  })

  it('accept overrides', () => {
    vi.stubEnv('VITE_CHAT_TIMEOUT_MS', '90000')
    expect(getChatTimeoutMs()).toBe(90000)
  })
})

describe('.env.example', () => {
  it('lists every VITE_* variable referenced in src', () => {
    const srcDir = dirname(fileURLToPath(import.meta.url))
    const example = readFileSync(join(srcDir, '..', '.env.example'), 'utf8')
    const declared = new Set(
      example
        .split(/\r?\n/)
        .map((l) => l.split('=')[0].trim())
        .filter(Boolean),
    )
    const used = new Set<string>()
    const walk = (dir: string) => {
      for (const name of readdirSync(dir)) {
        const p = join(dir, name)
        if (statSync(p).isDirectory()) walk(p)
        else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name)) {
          for (const m of readFileSync(p, 'utf8').matchAll(/VITE_[A-Z0-9_]+/g)) used.add(m[0])
        }
      }
    }
    walk(srcDir)
    expect(used.size).toBeGreaterThan(0)
    for (const name of used) expect(declared, name).toContain(name)
  })
})
