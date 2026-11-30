import type { ExtractableDocumentType, ExtractionRecord } from '../../services/types'

type Json = Record<string, unknown>
type Kind = 'text' | 'list'

const FIELDS: Record<ExtractableDocumentType, { scalars: [string, Kind][]; items?: string }> = {
  invoice: {
    scalars: [
      ['vendor_name', 'text'],
      ['invoice_number', 'text'],
      ['invoice_date', 'text'],
      ['due_date', 'text'],
      ['subtotal', 'text'],
      ['tax_amount', 'text'],
      ['total_amount', 'text'],
      ['currency', 'text'],
    ],
    items: 'line_items',
  },
  receipt: {
    scalars: [
      ['merchant_name', 'text'],
      ['document_number', 'text'],
      ['transaction_date', 'text'],
      ['total_amount', 'text'],
      ['payment_method', 'text'],
    ],
    items: 'items',
  },
  contract: {
    scalars: [
      ['parties', 'list'],
      ['effective_date', 'text'],
      ['expiration_date', 'text'],
      ['contract_value', 'text'],
      ['key_terms', 'list'],
      ['document_number', 'text'],
    ],
  },
}

const ITEM_KEYS = ['description', 'quantity', 'unit_price', 'amount']
export const OVERRIDE_TYPES: ExtractableDocumentType[] = ['invoice', 'receipt', 'contract']

function str(v: unknown): string {
  if (v === null || v === undefined) return ''
  return typeof v === 'object' ? JSON.stringify(v) : String(v)
}
function listToText(v: unknown): string {
  return Array.isArray(v) ? v.map(str).join('\n') : str(v)
}
function textToList(t: string): string[] {
  return t.split('\n').map((s) => s.trim()).filter(Boolean)
}

export interface ExtractionFieldFormProps {
  documentType: string | null
  extraction?: Pick<ExtractionRecord, 'field_confidence'> | null
  value: Json
  onChange: (next: Json) => void
  /** 422 envelope fields from ApiError.fields, keyed by field path (e.g. "line_items.0.amount"). */
  errors?: Record<string, string>
  /** Override select, rendered only when the document is unclassified. */
  overrideType?: ExtractableDocumentType | ''
  onOverrideTypeChange?: (t: ExtractableDocumentType | '') => void
}

function lookup(errors: Record<string, string> | undefined, path: string): string | undefined {
  if (!errors) return undefined
  const bracket = path.replace(/\.(\d+)(?=\.|$)/g, '[$1]')
  return errors[path] ?? errors[bracket] ?? errors[`corrected_json.${path}`]
}

function FieldError({ id, message }: { id: string; message?: string }) {
  if (!message) return null
  return (
    <p id={id} role="alert" className="mt-1 text-xs text-red-600">
      {message}
    </p>
  )
}

export default function ExtractionFieldForm({
  documentType,
  extraction,
  value,
  onChange,
  errors,
  overrideType = '',
  onOverrideTypeChange,
}: ExtractionFieldFormProps) {
  const unclassified = documentType === null || documentType === 'unclassified'
  const effective = (unclassified ? overrideType : documentType) as ExtractableDocumentType | ''
  const spec = effective ? FIELDS[effective] : undefined
  const confidence = extraction?.field_confidence ?? null

  const set = (key: string, v: unknown) => onChange({ ...value, [key]: v })

  const renderConfidence = (key: string) =>
    confidence && typeof confidence[key] === 'number' ? (
      <span data-testid={`confidence-${key}`} className="ml-2 text-xs text-slate-500">
        confidence {Math.round(confidence[key] * 100)}%
      </span>
    ) : null

  const items = spec?.items ? (Array.isArray(value[spec.items]) ? (value[spec.items] as Json[]) : []) : []

  const setItem = (idx: number, key: string, v: string) => {
    const k = spec!.items!
    const next = items.map((it, i) => (i === idx ? { ...it, [key]: v === '' ? null : v } : it))
    set(k, next)
  }

  return (
    <form className="space-y-3" onSubmit={(e) => e.preventDefault()} aria-label="Extracted fields">
      {unclassified && (
        <div>
          <label htmlFor="override-type" className="block text-sm font-medium">
            Document type
          </label>
          <select
            id="override-type"
            className="mt-1 rounded border border-slate-300 px-2 py-1 text-sm"
            value={overrideType}
            onChange={(e) => onOverrideTypeChange?.(e.target.value as ExtractableDocumentType | '')}
          >
            <option value="">Select a type...</option>
            {OVERRIDE_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          <FieldError id="err-document_type" message={lookup(errors, 'document_type')} />
        </div>
      )}
      {spec?.scalars.map(([key, kind]) => {
        const err = lookup(errors, key)
        const id = `field-${key}`
        return (
          <div key={key}>
            <label htmlFor={id} className="block text-sm font-medium">
              {key}
              {renderConfidence(key)}
            </label>
            {kind === 'list' ? (
              <textarea
                id={id}
                rows={3}
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                aria-invalid={err ? true : undefined}
                aria-describedby={err ? `err-${key}` : undefined}
                value={listToText(value[key])}
                onChange={(e) => set(key, textToList(e.target.value))}
              />
            ) : (
              <input
                id={id}
                type="text"
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                aria-invalid={err ? true : undefined}
                aria-describedby={err ? `err-${key}` : undefined}
                value={str(value[key])}
                onChange={(e) => set(key, e.target.value === '' ? null : e.target.value)}
              />
            )}
            <FieldError id={`err-${key}`} message={err} />
          </div>
        )
      })}
      {spec?.items && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{spec.items}</legend>
          {items.map((it, idx) => (
            <div key={idx} className="grid grid-cols-4 gap-2">
              {ITEM_KEYS.map((k) => {
                const path = `${spec.items}.${idx}.${k}`
                const err = lookup(errors, path)
                return (
                  <div key={k}>
                    <input
                      type="text"
                      aria-label={`${spec.items} ${idx + 1} ${k}`}
                      className="w-full rounded border border-slate-300 px-2 py-1 text-sm"
                      aria-invalid={err ? true : undefined}
                      value={str(it[k])}
                      onChange={(e) => setItem(idx, k, e.target.value)}
                    />
                    <FieldError id={`err-${path}`} message={err} />
                  </div>
                )
              })}
            </div>
          ))}
          <FieldError id={`err-${spec.items}`} message={lookup(errors, spec.items)} />
          <button
            type="button"
            className="rounded border border-slate-300 px-2 py-1 text-xs"
            onClick={() => set(spec.items!, [...items, { description: '' }])}
          >
            Add item
          </button>
        </fieldset>
      )}
    </form>
  )
}