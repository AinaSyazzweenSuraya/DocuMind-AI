import { useState } from 'react'
import { Info, MessageSquare, Send } from 'lucide-react'
import { CitationList } from '../components/chat/CitationList'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { MAX_QUESTION_LENGTH, useChat, validateQuestion } from '../hooks/useChat'
import type { ChatMessage } from '../hooks/useChat'

function MessageView({ message }: { message: ChatMessage }) {
  if (message.role === 'user') {
    return (
      <div data-testid="message-user" className="flex justify-end">
        <p className="max-w-[80%] whitespace-pre-wrap rounded-lg bg-blue-600 px-3 py-2 text-white">{message.content}</p>
      </div>
    )
  }
  const insufficient = message.citations.length === 0
  return (
    <div data-testid="message-assistant" className="flex justify-start">
      <div className="max-w-[80%] space-y-2 rounded-lg border bg-white px-3 py-2">
        <p className="whitespace-pre-wrap">{message.content}</p>
        {insufficient ? (
          <p data-testid="insufficient-context" className="flex items-center gap-1 text-sm text-gray-600">
            <Info aria-hidden="true" className="h-4 w-4" />
            Not enough information in your documents to answer this.
          </p>
        ) : (
          <CitationList citations={message.citations} />
        )}
      </div>
    </div>
  )
}

export default function Chat() {
  const { messages, isHistoryLoading, isSending, error, send, retry } = useChat()
  const [text, setText] = useState('')
  const problem = text.length > 0 ? validateQuestion(text) : null
  const tooLong = text.length > MAX_QUESTION_LENGTH
  const canSend = !isSending && validateQuestion(text) === null

  const submit = async () => {
    if (!canSend) return
    const q = text
    setText('')
    await send(q)
  }

  return (
    <div className="space-y-4">
      <h1 className="flex items-center gap-2 text-2xl font-bold">
        <MessageSquare aria-hidden="true" className="h-6 w-6" />
        Chat
      </h1>
      {isHistoryLoading && <LoadingSpinner label="Loading history" />}
      {!isHistoryLoading && messages.length === 0 && !isSending && (
        <p data-testid="chat-empty" className="rounded border border-dashed p-6 text-center text-gray-600">
          Ask a question about your documents.
        </p>
      )}
      <div data-testid="messages" className="space-y-3">
        {messages.map((m) => (
          <MessageView key={m.id} message={m} />
        ))}
      </div>
      {isSending && <LoadingSpinner label="Waiting for the answer" />}
      {error && (
        <div data-testid="chat-error" data-kind={error.kind}>
          <ErrorBanner error={new Error(error.message)} onRetry={() => void retry()} />
        </div>
      )}
      <form
        className="space-y-1"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <div className="flex gap-2">
          <textarea
            aria-label="Question"
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={2}
            className="flex-1 rounded border px-3 py-2"
          />
          <button
            type="submit"
            disabled={!canSend}
            className="inline-flex items-center gap-1 self-start rounded bg-blue-600 px-3 py-2 text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Send aria-hidden="true" className="h-4 w-4" />
            Send
          </button>
        </div>
        <p
          data-testid="char-counter"
          className={`text-sm ${tooLong ? 'text-red-700' : 'text-gray-600'}`}
        >
          {text.length} / {MAX_QUESTION_LENGTH}
        </p>
        {problem && (
          <p role="alert" data-testid="length-error" className="text-sm text-red-700">
            {problem}
          </p>
        )}
      </form>
    </div>
  )
}
