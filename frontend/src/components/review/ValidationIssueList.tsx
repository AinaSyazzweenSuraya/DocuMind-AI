import type { ReviewAcknowledgement, ValidationResultRecord } from '../../services/types'

/** Rules that failed for reasons other than the extracted data; these may be acknowledged. */
export const ACKNOWLEDGEABLE_RULES = ['duplicate']

export interface ValidationIssueListProps {
  results: ValidationResultRecord[]
  acknowledgements: ReviewAcknowledgement[]
  onAcknowledgementsChange: (next: ReviewAcknowledgement[]) => void
  /** 422 envelope fields; keys "acknowledgements" or "acknowledgements.<rule>" show beside the control. */
  errors?: Record<string, string>
}

export default function ValidationIssueList({
  results,
  acknowledgements,
  onAcknowledgementsChange,
  errors,
}: ValidationIssueListProps) {
  const failures = results.filter((r) => r.result === 'fail')
  if (failures.length === 0) {
    return <p className="text-sm text-slate-500">No validation failures.</p>
  }

  const find = (rule: string) => acknowledgements.find((a) => a.rule === rule)
  const toggle = (rule: string, on: boolean) =>
    onAcknowledgementsChange(
      on ? [...acknowledgements, { rule, reason: '' }] : acknowledgements.filter((a) => a.rule !== rule),
    )
  const setReason = (rule: string, reason: string) =>
    onAcknowledgementsChange(acknowledgements.map((a) => (a.rule === rule ? { ...a, reason } : a)))
  const errorFor = (rule: string) => errors?.[`acknowledgements.${rule}`] ?? errors?.acknowledgements

  return (
    <ul className="space-y-2" aria-label="Validation failures">
      {failures.map((f) => {
        const ack = find(f.validation_rule)
        const err = ack ? errorFor(f.validation_rule) : undefined
        return (
          <li key={f.validation_rule} className="rounded border border-amber-300 bg-amber-50 p-2 text-sm">
            <p>
              <span className="font-medium">{f.validation_rule}</span>: {f.details}
            </p>
            {ACKNOWLEDGEABLE_RULES.includes(f.validation_rule) && (
              <div className="mt-2">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={Boolean(ack)}
                    onChange={(e) => toggle(f.validation_rule, e.target.checked)}
                  />
                  Acknowledge {f.validation_rule}
                </label>
                {ack && (
                  <input
                    type="text"
                    aria-label={`Reason for ${f.validation_rule}`}
                    className="mt-1 w-full rounded border border-slate-300 px-2 py-1"
                    value={ack.reason}
                    aria-invalid={err ? true : undefined}
                    onChange={(e) => setReason(f.validation_rule, e.target.value)}
                  />
                )}
                {err && (
                  <p role="alert" className="mt-1 text-xs text-red-600">
                    {err}
                  </p>
                )}
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}