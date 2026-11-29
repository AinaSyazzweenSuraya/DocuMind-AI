import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

// This file excludes itself from the scan because its pattern sources name the markers.
const forbidden: [string, RegExp][] = [
  ['it.skip', new RegExp('\\bit\\.' + 'skip\\b')],
  ['test.skip', new RegExp('\\btest\\.' + 'skip\\b')],
  ['describe.skip', new RegExp('\\bdescribe\\.' + 'skip\\b')],
  ['.todo', new RegExp('\\.' + 'todo\\b')],
  ['xit', new RegExp('\\bx' + 'it\\s*\\(')],
  ['xdescribe', new RegExp('\\bx' + 'describe\\s*\\(')],
  ['.only', new RegExp('\\.' + 'only\\b')],
  ['skipIf', new RegExp('skip' + 'If\\b')],
]

function collect(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) {
      if (name !== 'node_modules') out.push(...collect(full))
    } else if (/\.test\.tsx?$/.test(name) && name !== 'noSkip.test.ts') {
      out.push(full)
    }
  }
  return out
}

describe('no skipped or focused frontend tests', () => {
  it('has no skip, todo, only or skipIf markers', () => {
    const srcDir = resolve(__dirname)
    const files = collect(srcDir)
    expect(files.length).toBeGreaterThan(0)
    const found: string[] = []
    for (const file of files) {
      const lines = readFileSync(file, 'utf-8').split(/\r?\n/)
      lines.forEach((line, i) => {
        for (const [label, re] of forbidden) {
          if (re.test(line)) found.push(`${file}:${i + 1}: ${label}`)
        }
      })
    }
    expect(found).toEqual([])
  })
})
