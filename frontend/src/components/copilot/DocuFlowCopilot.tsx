import { Bot, LoaderCircle, Minus, Send, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api/client'

type ChatItem = {
  id: string
  role: 'user' | 'assistant'
  text: string
  navigation?: Array<{ label: string; path: string }>
}

const SUGGESTIONS = [
  'Which documents are awaiting approval?',
  'Which organizations are inactive?',
  'Compare organization performance.',
  'How much time has the application saved?',
]

export function DocuFlowCopilot() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [minimized, setMinimized] = useState(false)
  const [question, setQuestion] = useState('')
  const [loading, setLoading] = useState(false)
  const [messages, setMessages] = useState<ChatItem[]>([])
  const [status, setStatus] = useState<{ online: boolean; status: string } | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    void api.admin.copilotStatus()
      .then((value) => {
        if (active) setStatus({ online: value.online, status: value.status })
      })
      .catch(() => {
        if (active) setStatus({ online: false, status: 'Offline' })
      })
    return () => { active = false }
  }, [])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight })
  }, [messages, loading])

  async function send(text: string) {
    const trimmed = text.trim()
    if (!trimmed || loading) return
    setQuestion('')
    setMessages((current) => [
      ...current,
      { id: `${Date.now()}-user`, role: 'user', text: trimmed },
    ])
    setLoading(true)
    try {
      const result = await api.admin.copilotChat(trimmed)
      setMessages((current) => [
        ...current,
        {
          id: `${Date.now()}-assistant`,
          role: 'assistant',
          text: result.answer,
          navigation: result.navigation,
        },
      ])
    } catch {
      setMessages((current) => [
        ...current,
        {
          id: `${Date.now()}-error`,
          role: 'assistant',
          text: 'DocuFlow Copilot could not complete this request. Check backend connectivity and try again.',
        },
      ])
    } finally {
      setLoading(false)
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        className="copilot-launcher"
        aria-label="Open DocuFlow Copilot"
        onClick={() => setOpen(true)}
      >
        <Bot size={21} aria-hidden="true" />
      </button>
    )
  }

  if (minimized) {
    return (
      <button
        type="button"
        className="copilot-minimized"
        aria-label="Restore DocuFlow Copilot"
        onClick={() => setMinimized(false)}
      >
        <Bot size={17} aria-hidden="true" />
        <span>DocuFlow Copilot</span>
      </button>
    )
  }

  return (
    <section className="copilot-window" role="dialog" aria-label="DocuFlow Copilot" aria-modal="false">
      <header className="copilot-header">
        <div className="copilot-title">
          <span className="copilot-title__icon"><Bot size={17} aria-hidden="true" /></span>
          <div>
            <strong>DocuFlow Copilot</strong>
            <span className={status?.online ? 'copilot-status copilot-status--online' : 'copilot-status copilot-status--offline'}>
              {status?.status ?? 'Checking'}
            </span>
          </div>
        </div>
        <div className="copilot-header__actions">
          <button type="button" className="icon-button" aria-label="Clear conversation" title="Clear conversation" onClick={() => setMessages([])}>
            <Trash2 size={15} />
          </button>
          <button type="button" className="icon-button" aria-label="Minimize Copilot" onClick={() => setMinimized(true)}>
            <Minus size={16} />
          </button>
          <button type="button" className="icon-button" aria-label="Close Copilot" onClick={() => setOpen(false)}>
            <X size={16} />
          </button>
        </div>
      </header>

      <div className="copilot-messages" ref={scrollRef} aria-live="polite">
        {messages.length === 0 ? (
          <div className="copilot-empty">
            <p>Ask about organizations, employees, documents, authorization or reports.</p>
            <div className="copilot-suggestions" aria-label="Suggested questions">
              {SUGGESTIONS.map((suggestion) => (
                <button type="button" key={suggestion} onClick={() => void send(suggestion)}>{suggestion}</button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((message) => (
            <div key={message.id} className={`copilot-message copilot-message--${message.role}`}>
              <div className="copilot-message__bubble">
                <p>{message.text}</p>
                {message.navigation?.length ? (
                  <div className="copilot-links">
                    {message.navigation.map((item) => (
                      <button type="button" key={item.path} onClick={() => navigate(item.path)}>{item.label}</button>
                    ))}
                  </div>
                ) : null}
              </div>
            </div>
          ))
        )}
        {loading ? (
          <div className="copilot-message copilot-message--assistant">
            <div className="copilot-message__bubble copilot-loading">
              <LoaderCircle size={15} className="processing-spinner" aria-label="Loading" />
              <span>Analyzing recorded data…</span>
            </div>
          </div>
        ) : null}
      </div>

      <form
        className="copilot-input"
        onSubmit={(event) => {
          event.preventDefault()
          void send(question)
        }}
      >
        <label className="visually-hidden" htmlFor="copilot-question">Message DocuFlow Copilot</label>
        <input
          id="copilot-question"
          value={question}
          maxLength={2000}
          placeholder="Ask a business question…"
          disabled={loading}
          onChange={(event) => setQuestion(event.currentTarget.value)}
        />
        <button type="submit" aria-label="Send message" disabled={!question.trim() || loading}>
          <Send size={16} />
        </button>
      </form>
    </section>
  )
}
