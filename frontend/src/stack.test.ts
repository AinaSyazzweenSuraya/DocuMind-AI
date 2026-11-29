import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

// Requirement 12.3: TypeScript, Tailwind CSS and Lucide React.
const srcDir = dirname(fileURLToPath(import.meta.url))

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else out.push(p)
  }
  return out
}

describe('frontend technology stack', () => {
  it('uses TypeScript, Tailwind CSS and Lucide React with no plain JavaScript sources', () => {
    const pkg = JSON.parse(readFileSync(join(srcDir, '..', 'package.json'), 'utf8').replace(/^\uFEFF/, ''))
    const deps = { ...pkg.dependencies, ...pkg.devDependencies }
    for (const name of ['typescript', 'tailwindcss', 'lucide-react']) expect(deps, name).toHaveProperty(name)
    const files = walk(srcDir)
    expect(files.filter((f) => /\.(js|jsx)$/.test(f))).toEqual([])
    expect(readFileSync(join(srcDir, 'index.css'), 'utf8')).toContain('tailwindcss')
    const sources = files.filter((f) => /\.tsx$/.test(f) && !/\.test\.tsx$/.test(f))
    expect(sources.some((f) => readFileSync(f, 'utf8').includes("from 'lucide-react'"))).toBe(true)
  })
})
