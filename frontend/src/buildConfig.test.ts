import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// Task 57.1 (Req 15.4, 15.6): the frontend is a static Vite build with no server runtime,
// and only non-secret VITE_* variables are read at build time.
const srcDir = dirname(fileURLToPath(import.meta.url))
const root = join(srcDir, '..')

const ALLOWED_VITE_VARS = new Set([
  'VITE_API_BASE_URL',
  'VITE_POLL_INTERVAL_MS',
  'VITE_REQUEST_TIMEOUT_MS',
  'VITE_CHAT_TIMEOUT_MS',
])

function sourceFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) sourceFiles(p, out)
    else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name)) out.push(p)
  }
  return out
}

describe('static build configuration', () => {
  const viteConfig = readFileSync(join(root, 'vite.config.ts'), 'utf8')
  const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8').replace(/^\uFEFF/, ''))

  it('vite config has no SSR or server-side adapter', () => {
    expect(viteConfig).not.toMatch(/\bssr\b/i)
    expect(viteConfig).not.toMatch(/adapter|express|fastify|koa|hono/i)
  })

  it('has no server entry file', () => {
    for (const f of ['server.js', 'server.ts', 'src/entry-server.tsx', 'src/entry-server.ts', 'src/server.ts']) {
      expect(existsSync(join(root, f)), f).toBe(false)
    }
  })

  it('has no server runtime dependency', () => {
    const deps = Object.keys({ ...pkg.dependencies, ...pkg.devDependencies })
    const forbidden = /^(express|fastify|koa|hono|next|@remix-run\/.*|@sveltejs\/kit|nuxt|@hono\/.*)$/
    expect(deps.filter((d) => forbidden.test(d))).toEqual([])
  })

  it('build script is a static vite build with no SSR flag', () => {
    expect(pkg.scripts.build).toMatch(/\bvite build\b/)
    expect(pkg.scripts.build).not.toMatch(/--ssr/)
    expect(pkg.scripts.start ?? '').not.toMatch(/node |serve|express/)
  })

  it('reads only allowed non-secret VITE_* variables from import.meta.env', () => {
    const used = new Set<string>()
    for (const f of sourceFiles(srcDir)) {
      for (const m of readFileSync(f, 'utf8').matchAll(/import\.meta\.env\.(VITE_[A-Z0-9_]+)/g)) used.add(m[1])
    }
    expect(used.has('VITE_API_BASE_URL')).toBe(true)
    for (const v of used) {
      expect(ALLOWED_VITE_VARS.has(v), v).toBe(true)
      expect(v).not.toMatch(/TOKEN|SECRET|KEY|PASSWORD|AUTH/)
    }
  })

  it('.env.example declares no secret-looking variable', () => {
    const example = readFileSync(join(root, '.env.example'), 'utf8')
    for (const m of example.matchAll(/^\s*(VITE_[A-Z0-9_]+)\s*=/gm)) {
      expect(m[1]).not.toMatch(/TOKEN|SECRET|KEY|PASSWORD|AUTH/)
    }
  })
})
