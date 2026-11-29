import type { DocumentRecord, JobStatus } from '../services/types'

export interface JobStatusPanelProps {
  document: DocumentRecord
  jobs: JobStatus[]
}

export function JobStatusPanel({ document, jobs }: JobStatusPanelProps) {
  const latest = jobs.length > 0 ? jobs[jobs.length - 1] : undefined
  return (
    <section className="space-y-2 rounded border p-3" aria-label="Job status">
      <p>
        Document status: <span data-testid="document-status">{document.status}</span>
      </p>
      {latest && (
        <p>
          Job status: <span data-testid="job-status">{latest.status}</span>
        </p>
      )}
      {document.status === 'FAILED' && (
        <div data-testid="failure-info" className="rounded border border-red-300 bg-red-50 p-2 text-red-800">
          <p>Failed stage: {document.failed_stage ?? 'unknown'}</p>
          <p>Last error: {document.last_error ?? 'unknown'}</p>
        </div>
      )}
      {document.status === 'NEEDS_REVIEW' && (
        <div data-testid="review-info" className="rounded border border-blue-300 bg-blue-50 p-2 text-blue-800">
          <p>Review reason: {document.review_reason ?? 'unspecified'}</p>
        </div>
      )}
      {jobs.length > 0 && (
        <ul className="text-sm text-gray-700" aria-label="Jobs">
          {jobs.map((j, i) => (
            <li key={j.id ?? j.job_id ?? i} data-testid="job-item">
              {j.id ?? j.job_id ?? `job ${i + 1}`}: {j.status}
              {j.current_stage ? ` (${j.current_stage})` : ''}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
