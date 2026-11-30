import { useCallback, useEffect, useRef, useState } from 'react'
import { chat, getChatHistory } from '../services/api'
import type { ChatConversation, Citation } from '../services/types'

export const MAX_QUESTION_LENGTH = 2000

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
}

export type ChatErrorKind = 'validation' | 'llm' | 'search' | 'timeout' | 'other'

export interface ChatError {
  kind: ChatErrorKind
  message: string
}

export function classifyChatError(e: unknown): ChatError {
  const err = e as { code?: string; status?: number; message?: string }
  const message = err?.message ?? String(e)
  if (err?.code === 'TIMEOUT') return { kind: 'timeout', message: 'The answer took too long. Please retry.' }
  if (err?.code === 'LLM_UNAVAILABLE' || err?.status === 502)
    return { kind: 'llm', message: 'The language model is unavailable. Please retry later.' }
  if (err?.code === 'SEARCH_UNAVAILABLE' || err?.status === 503)
    return { kind: 'search', message: 'Search is unavailable. Please retry later.' }
  if (err?.status === 422) return { kind: 'validation', message: message || 'The question was rejected.' }
  return { kind: 'other', message }
}

export function validateQuestion(question: string): string | null {
  const len = question.trim().length
  if (len < 1) return 'Enter a question.'
  if (question.length > MAX_QUESTION_LENGTH) return `The question must be at most ${MAX_QUESTION_LENGTH} characters.`
  return null
}

let counter = 0
const nextId = () => `m${++counter}`

function conversationToMessages(c: ChatConversation): ChatMessage[] {
  return c.messages.map((m) => ({
    id: nextId(),
    role: m.role,
    content: m.content,
    citations: m.citations ?? [],
  }))
}

export interface UseChat {
  messages: ChatMessage[]
  conversationId: string | undefined
  isHistoryLoading: boolean
  isSending: boolean
  error: ChatError | null
  send: (question: string) => Promise<boolean>
  retry: () => Promise<void>
}

export function useChat(): UseChat {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = useState<string | undefined>(undefined)
  const [isHistoryLoading, setHistoryLoading] = useState(true)
  const [isSending, setSending] = useState(false)
  const [error, setError] = useState<ChatError | null>(null)
  const pending = useRef<string | null>(null)
  const convRef = useRef<string | undefined>(undefined)
  const mounted = useRef(true)
  const touched = useRef(false)

  useEffect(() => {
    mounted.current = true
    getChatHistory()
      .then((list) => {
        if (!mounted.current || touched.current || !list || list.length === 0) return
        const sorted = [...list].sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? ''))
        const latest = sorted[sorted.length - 1]
        convRef.current = latest.conversation_id
        setConversationId(latest.conversation_id)
        setMessages(conversationToMessages(latest))
      })
      .catch((e) => {
        if (mounted.current) setError(classifyChatError(e))
      })
      .finally(() => {
        if (mounted.current) setHistoryLoading(false)
      })
    return () => {
      mounted.current = false
    }
  }, [])

  const ask = useCallback(async (question: string) => {
    setSending(true)
    setError(null)
    try {
      const res = await chat({ question, ...(convRef.current ? { conversation_id: convRef.current } : {}) })
      if (!mounted.current) return true
      if (res.conversation_id) {
        convRef.current = res.conversation_id
        setConversationId(res.conversation_id)
      }
      pending.current = null
      setMessages((m) => [
        ...m,
        { id: nextId(), role: 'assistant', content: res.answer, citations: res.citations ?? [] },
      ])
      return true
    } catch (e) {
      if (mounted.current) setError(classifyChatError(e))
      return false
    } finally {
      if (mounted.current) setSending(false)
    }
  }, [])

  const send = useCallback(
    async (question: string) => {
      if (validateQuestion(question) !== null) return false
      touched.current = true
      pending.current = question
      setMessages((m) => [...m, { id: nextId(), role: 'user', content: question, citations: [] }])
      return ask(question)
    },
    [ask],
  )

  const retry = useCallback(async () => {
    if (pending.current) await ask(pending.current)
  }, [ask])

  return { messages, conversationId, isHistoryLoading, isSending, error, send, retry }
}
