export interface ErrorBannerProps {
  /** An ApiError or any Error; its message is shown. */
  error: Error
  onRetry: () => void
}

export function ErrorBanner({ error, onRetry }: ErrorBannerProps) {
  return (
    <div
      role="alert"
      className="flex items-center justify-between gap-4 rounded border border-red-300 bg-red-50 px-4 py-2 text-red-800"
    >
      <span>{error.message}</span>
      <button
        type="button"
        onClick={onRetry}
        className="rounded border border-red-400 px-3 py-1 hover:bg-red-100"
      >
        Retry
      </button>
    </div>
  )
}
