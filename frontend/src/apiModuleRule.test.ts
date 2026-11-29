import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

// API module rule (Req 12.2, 12.9, decision D-AXIOM): all HTTP goes through
// src/services/api.ts. This file excludes itself because its sources name the markers.
// The module's own unit test (services/api.test.ts) drives it through axios adapters and errors.
const API_MODULE_FILES = ['services/api.ts', 'services/api.test.ts']

const onlyInApiModule: [string, RegExp][] = [
  ['axios', new RegExp('\\b' + 'axios\\b')],
  ['fetch(', new RegExp('\\b' + 'fetch\\s*\\(')],
]

const nowhere: [string, RegExp][] = [
  ['XMLHttpRequest', new RegExp('XMLHttp' + 'Request')],
  ['EventSource', new RegExp('Event' + 'Source')],
]

const imgTag = new RegExp('<img\\b[^>]*?\\bsrc\\s*=\\s*("[^"]*"|\'[^\']*\'|\\{[^}]*\\})', 'g')
const badImgSrc = new RegExp(
  'VITE_API_' + 'BASE_URL|getApi' + 'BaseUrl|["\'`{]\\s*/api\\b|["\'`]/api\\b',
)

export function findViolations(relPath: string, text: string): string[] {
  const path = relPath.replace(/\\/g, '/')
  const found: string[] = []
  if (!API_MODULE_FILES.includes(path)) {
    for (const [label, re] of onlyInApiModule) if (re.test(text)) found.push(label)
  }
  for (const [label, re] of nowhere) if (re.test(text)) found.push(label)
  for (const m of text.matchAll(imgTag)) {
    if (badImgSrc.test(m[1])) found.push('<img src> uses backend URL or /api path')
  }
  return found
}

function collect(dir: string): string[] {
  const out: string[] = []
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) {
      if (name !== 'node_modules') out.push(...collect(full))
    } else if (/\.(tsx?|jsx?)$/.test(name) && name !== 'apiModuleRule.test.ts') {
      out.push(full)
    }
  }
  return out
}

describe('API module rule source scan', () => {
  it('keeps axios and fetch inside services/api.ts and forbids XHR, EventSource and backend image URLs', () => {
    const srcDir = resolve(__dirname)
    const files = collect(srcDir)
    expect(files.length).toBeGreaterThan(0)
    const found: string[] = []
    for (const file of files) {
      const rel = relative(srcDir, file)
      for (const v of findViolations(rel, readFileSync(file, 'utf-8'))) {
        found.push(`${rel}: ${v}`)
      }
    }
    expect(found).toEqual([])
  })

  it('self-check: the detector flags bad snippets and accepts good ones', () => {
    const bad: [string, string, string][] = [
      ['components/A.tsx', "import axios from 'axios'", 'axios'],
      ['components/A.tsx', 'const r = await fetch("/x")', 'fetch('],
      ['components/A.tsx', 'window.fetch (url)', 'fetch('],
      ['services/other.ts', 'const x = new XMLHttpRequest()', 'XMLHttpRequest'],
      ['services/api.ts', "const s = new EventSource('/s')", 'EventSource'],
      ['components/A.tsx', '<img src={`${import.meta.env.VITE_API_BASE_URL}/p.png`} />', '<img src>'],
      ['components/A.tsx', '<img alt="" src={getApiBaseUrl() + "/p"} />', '<img src>'],
      ['components/A.tsx', '<img src="/api/documents/1/pages/1/image" />', '<img src>'],
      ['components/A.tsx', "<img\n  src='/api/x'\n/>", '<img src>'],
    ]
    for (const [path, text, label] of bad) {
      const v = findViolations(path, text)
      expect(v.some((x) => x.startsWith(label)), `${text} -> ${v}`).toBe(true)
    }
    const good: [string, string][] = [
      ['services/api.ts', "import axios from 'axios'\nawait fetch('/x')"],
      ['components/A.tsx', '<img src={blobUrl} alt="page" />'],
      ['components/A.tsx', '<img src="/logo.svg" />'],
      ['components/A.tsx', "vi.mock('../services/api')"],
    ]
    for (const [path, text] of good) {
      expect(findViolations(path, text), text).toEqual([])
    }
  })
})
