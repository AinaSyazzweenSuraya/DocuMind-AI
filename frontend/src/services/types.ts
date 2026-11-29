export type ServiceState = 'available' | 'unavailable'

export interface HealthStatus {
  status: 'healthy' | 'degraded'
  services: {
    backend: ServiceState
    database: ServiceState
    ollama: ServiceState
    vector_store: ServiceState
  }
}

/** Error raised by every failed call in services/api.ts. status 0 means no HTTP response. */
export class ApiError extends Error {
  readonly code: string
  readonly status: number
  readonly fields?: Record<string, string>

  constructor(code: string, message: string, status: number, fields?: Record<string, string>) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.fields = fields
  }
}
