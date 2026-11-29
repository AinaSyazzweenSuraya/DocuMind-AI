import { CheckCircle2, XCircle } from 'lucide-react'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { useAsync } from '../hooks/useAsync'
import { getDashboardStats, getHealth } from '../services/api'
import type { DashboardStats, DocumentStatus, HealthStatus, ServiceState } from '../services/types'

const SERVICE_LABELS: Record<keyof HealthStatus['services'], string> = {
  backend: 'Backend',
  database: 'Database',
  ollama: 'Ollama',
  vector_store: 'Vector store',
}

function ServiceBadge({ name, state }: { name: string; state: ServiceState }) {
  const ok = state === 'available'
  const Icon = ok ? CheckCircle2 : XCircle
  return (
    <li
      data-testid={`service-${name}`}
      className={`flex items-center justify-between rounded border px-3 py-2 ${
        ok ? 'border-green-300 bg-green-50 text-green-800' : 'border-red-300 bg-red-50 text-red-800'
      }`}
    >
      <span className="font-medium">{name}</span>
      <span className="flex items-center gap-1 text-sm">
        <Icon aria-hidden="true" className="h-4 w-4" />
        {ok ? 'Available' : 'Unavailable'}
      </span>
    </li>
  )
}

const STATUSES: DocumentStatus[] = ['PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'NEEDS_REVIEW', 'APPROVED']
const TYPES = ['invoice', 'receipt', 'contract', 'unclassified', 'none']

function CountTile({ id, label, value }: { id: string; label: string; value: number }) {
  return (
    <div data-testid={`count-${id}`} className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h4 className="text-sm font-medium text-gray-500">{label}</h4>
      <p className="mt-2 text-2xl font-semibold">{value}</p>
    </div>
  )
}

function StatsSection({ stats }: { stats: DashboardStats }) {
  const status = (s: string) => stats.by_status?.[s as DocumentStatus] ?? 0
  const total = STATUSES.reduce((sum, s) => sum + status(s), 0)
  const types = Array.from(new Set([...TYPES, ...Object.keys(stats.by_type ?? {})]))
  if (total === 0) {
    return (
      <p data-testid="empty-state" className="rounded border border-dashed border-gray-300 p-4 text-gray-600">
        No documents yet. Upload a document to see counts here.
      </p>
    )
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-3">
        <CountTile id="total" label="Total documents" value={total} />
        <CountTile id="awaiting_review" label="Awaiting review" value={stats.awaiting_review ?? 0} />
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {STATUSES.map((s) => (
          <CountTile key={s} id={`status-${s}`} label={s} value={status(s)} />
        ))}
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {types.map((k) => (
          <CountTile key={k} id={`type-${k}`} label={`Type: ${k}`} value={stats.by_type?.[k] ?? 0} />
        ))}
      </div>
    </div>
  )
}
export default function Dashboard() {
  const { data, isLoading, error, refetch } = useAsync(getHealth)
  const stats = useAsync(getDashboardStats)

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <p className="text-gray-600">Overview of DocuMind AI.</p>
      </header>

      <section aria-labelledby="system-health" className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <h2 id="system-health" className="text-lg font-semibold">
            System health
          </h2>
          {data && (
            <span
              data-testid="overall-status"
              className={`rounded-full px-3 py-1 text-sm font-medium ${
                data.status === 'healthy' ? 'bg-green-100 text-green-800' : 'bg-yellow-100 text-yellow-800'
              }`}
            >
              {data.status === 'healthy' ? 'Healthy' : 'Degraded'}
            </span>
          )}
        </div>
        {error && <ErrorBanner error={error} onRetry={() => void refetch()} />}
        {isLoading && !data && <LoadingSpinner label="Checking system health" />}
        {data && !error && (
          <ul className="grid gap-2 sm:grid-cols-2">
            {(Object.keys(SERVICE_LABELS) as (keyof HealthStatus['services'])[]).map((key) => (
              <ServiceBadge key={key} name={SERVICE_LABELS[key]} state={data.services[key]} />
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="doc-counts" className="space-y-3">
        <h2 id="doc-counts" className="text-lg font-semibold">
          Documents
        </h2>
        {stats.error && <ErrorBanner error={stats.error} onRetry={() => void stats.refetch()} />}
        {stats.isLoading && !stats.data && <LoadingSpinner label="Loading document counts" />}
        {stats.data && !stats.error && <StatsSection stats={stats.data} />}
      </section>
    </div>
  )
}
