import { CheckCircle2, XCircle } from 'lucide-react'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { useAsync } from '../hooks/useAsync'
import { getHealth } from '../services/api'
import type { HealthStatus, ServiceState } from '../services/types'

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

function PlaceholderCard({ title }: { title: string }) {
  return (
    <section className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
      <h3 className="text-sm font-medium text-gray-500">{title}</h3>
      <p className="mt-2 text-2xl font-semibold text-gray-400">—</p>
      <p className="text-xs text-gray-400">Coming in Phase 2</p>
    </section>
  )
}

export default function Dashboard() {
  const { data, isLoading, error, refetch } = useAsync(getHealth)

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

      <div className="grid gap-4 sm:grid-cols-3">
        <PlaceholderCard title="Total documents" />
        <PlaceholderCard title="Processed documents" />
        <PlaceholderCard title="Pending documents" />
      </div>
    </div>
  )
}
