import { useEffect, useRef, useState } from 'react'
import type { useAiSession } from '../../hooks/useAiSession'
import type { ToolCallEntry } from '../../types/ai'
import AssistantText from './AssistantText'
import ApprovalBar from './ApprovalBar'
import BulkApprovalBar from './BulkApprovalBar'
import HistoryPane from './HistoryPane'
import SettingsPane from './SettingsPane'
import ToolCallRow from './ToolCallRow'
import { isPendingApproval } from './proposals'
import { Card, Field, IconButton, Textarea } from '../ui'
import { Sparkles, Send, Square } from '../ui/icons'

const SUGGESTIONS = [
  'How many records do I have?',
  'What field types does civex support?',
  'Create a workflow that extracts dates from filenames',
]

interface AiChatBodyProps {
  session: ReturnType<typeof useAiSession>
  showSettings: boolean
  showHistory: boolean
  onCloseSettings: () => void
  onCloseHistory: () => void
  /** The full-page /ai tab centers content in a readable column; the
   * docked side panel fills its (narrower) width edge-to-edge instead. */
  centered?: boolean
}

// The chat surface itself — messages, input, and the settings/history
// sub-panes — shared verbatim between the docked side panel (AiPanel) and
// the standalone full-page tab (AiPage). Only the chrome around it (header,
// container sizing) differs between the two.
export default function AiChatBody({
  session,
  showSettings,
  showHistory,
  onCloseSettings,
  onCloseHistory,
  centered,
}: AiChatBodyProps) {
  const {
    entries,
    busy,
    cancel,
    sendMessage,
    resolveAndContinue,
    sessions,
    startNewChat,
    restoreSession,
    deleteSession,
  } = session
  const [input, setInput] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  // How many approvals are being applied: while any is, the others wait, so
  // one change is never applied twice (by "Approve all" and its own button).
  const [applying, setApplying] = useState(0)
  const onApplying = (on: boolean) => setApplying((n) => n + (on ? 1 : -1))

  // Follows the newest message while the list is read at its end; scrolled up
  // to read, it stays where it is while an answer arrives.
  const atEnd = useRef(true)
  useEffect(() => {
    const el = listRef.current
    if (el && atEnd.current) el.scrollTop = el.scrollHeight
  }, [entries, showSettings, showHistory])

  async function handleSend() {
    const text = input.trim()
    if (!text || busy) return
    setInput('')
    atEnd.current = true
    await sendMessage(text)
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    // Enter that confirms a word being composed (an input method's) is not
    // "send".
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      handleSend()
    }
  }

  // Every unresolved proposal from the thread, in chronological order. A
  // single turn can propose several changes at once (e.g. parallel tool
  // calls), so this is a list, not a single entry — each gets its own card
  // (keyed by id) rather than forcing one-at-a-time reverse-order approval.
  const pendingEntries: ToolCallEntry[] = busy
    ? []
    : entries.filter(
        (e): e is ToolCallEntry =>
          e.kind === 'tool_call' && isPendingApproval(e),
      )

  const wrapClass = centered ? 'max-w-3xl mx-auto w-full' : ''

  // Said to a screen reader once an answer has settled, not word by word as
  // it arrives.
  const last = entries[entries.length - 1]
  const announced = busy
    ? 'The assistant is answering.'
    : pendingEntries.length > 0
      ? 'The assistant needs your approval.'
      : last?.kind === 'assistant'
        ? last.text
        : ''

  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      {showSettings && (
        <div className="flex-1 overflow-y-auto">
          <div className={wrapClass}>
            <SettingsPane onSaved={onCloseSettings} />
          </div>
        </div>
      )}

      {showHistory && (
        <div className={`flex-1 min-h-0 flex flex-col ${wrapClass}`}>
          <HistoryPane
            sessions={sessions}
            onRestore={(s) => {
              restoreSession(s)
              onCloseHistory()
            }}
            onDelete={deleteSession}
            onNewChat={() => {
              startNewChat()
              onCloseHistory()
            }}
          />
        </div>
      )}

      <div
        ref={listRef}
        onScroll={(e) => {
          const el = e.currentTarget
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
        }}
        className={`flex-1 overflow-y-auto px-4 py-4 space-y-3 ${showSettings || showHistory ? 'hidden' : ''}`}
      >
        <div className={`space-y-3 ${wrapClass}`}>
          {entries.length === 0 && (
            <div className="text-center py-12 text-fg-muted text-sm space-y-3">
              <Sparkles size={28} className="mx-auto" />
              <p className="font-medium text-fg">Ask me anything</p>
              <div className="text-xs space-y-2 text-left max-w-[280px] mx-auto">
                <p className="text-fg-muted">Try:</p>
                {SUGGESTIONS.map((s) => (
                  <Card
                    key={s}
                    onClick={() => {
                      setInput(s)
                      textareaRef.current?.focus()
                    }}
                    className="px-1 py-0.5"
                  >
                    <span className="text-sm text-fg">{s}</span>
                  </Card>
                ))}
              </div>
            </div>
          )}

          {entries.map((entry, i) => {
            if (entry.kind === 'user') {
              return (
                <div key={i} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-tr-sm px-4 py-2 bg-nav-bg text-nav-fg text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">
                    <span className="sr-only">You: </span>
                    {entry.text}
                  </div>
                </div>
              )
            }
            if (entry.kind === 'assistant') {
              return (
                <div key={i} className="flex justify-start">
                  <div className="max-w-[95%] min-w-0 [overflow-wrap:anywhere]">
                    <span className="sr-only">Assistant: </span>
                    <AssistantText
                      text={entry.text}
                      streaming={entry.streaming}
                      error={entry.error}
                    />
                  </div>
                </div>
              )
            }
            return <ToolCallRow key={i} entry={entry} />
          })}
        </div>
        <div role="status" className="sr-only">
          {announced}
        </div>
      </div>

      <div
        className={`border-t border-border p-3 bg-canvas-subtle ${showSettings || showHistory ? 'hidden' : ''}`}
      >
        <div className={wrapClass}>
          {pendingEntries.length > 0 ? (
            <div className="space-y-2">
              <BulkApprovalBar
                entries={pendingEntries}
                onResolve={resolveAndContinue}
                locked={applying > 0}
                onApplying={onApplying}
              />
              <div
                className={`space-y-2 ${pendingEntries.length > 2 ? 'max-h-64 overflow-y-auto pr-1' : ''}`}
              >
                {pendingEntries.map((e) => (
                  <ApprovalBar
                    key={e.id}
                    entry={e}
                    onResolve={resolveAndContinue}
                    locked={applying > 0}
                    onApplying={onApplying}
                  />
                ))}
              </div>
            </div>
          ) : (
            <>
              <div className="flex gap-2 items-end">
                <Field label="Message" hideLabel className="flex-1">
                  <Textarea
                    ref={textareaRef}
                    value={input}
                    onValue={setInput}
                    onKeyDown={handleKeyDown}
                    placeholder="Ask about your data or describe a workflow…"
                    rows={2}
                    className="resize-none"
                  />
                </Field>
                <IconButton
                  icon={busy ? Square : Send}
                  variant="default"
                  size="md"
                  className="shrink-0 bg-accent text-fg-on-emphasis hover:bg-accent-emphasis hover:text-fg-on-emphasis"
                  aria-label={busy ? 'Stop generating' : 'Send'}
                  onClick={busy ? cancel : handleSend}
                  disabled={!busy && !input.trim()}
                  iconProps={busy ? { fill: 'currentColor' } : undefined}
                />
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
