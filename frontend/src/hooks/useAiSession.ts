import { useEffect, useRef, useState } from 'react'
import { useAiChat } from './useAiChat'
import type {
  ChatEntry,
  ResolvedEntry,
  StoredSession,
  UserEntry,
} from '../types/ai'
import { projectKey } from '../utils/host'
import { keep, keptJson } from '../utils/kept'

const sessionsKey = () => projectKey('civex-ai-sessions')
const MAX_SESSIONS = 15

// What was kept may be from another version, or not ours: only sessions with
// a list of entries are read, so one bad value cannot take the page down.
function loadSessions(): StoredSession[] {
  const stored = keptJson<unknown>(sessionsKey(), [])
  if (!Array.isArray(stored)) return []
  return stored.filter(
    (s): s is StoredSession =>
      typeof s === 'object' &&
      s !== null &&
      Array.isArray((s as StoredSession).entries),
  )
}
const newSessionId = () => `${Date.now()}`
const saveSessions = (sessions: StoredSession[]) =>
  keep(sessionsKey(), JSON.stringify(sessions))

/** Owns everything the AI chat UI needs beyond the raw model stream: the
 * localStorage-backed session list (History pane), which session is active,
 * and turning a settled stream into a saved session. Kept separate from
 * useAiChat so that hook stays focused purely on the network/stream
 * concern — this is what both the docked panel and the standalone /ai tab
 * mount, so a chat started in one and revisited from the other picks up
 * from the same saved sessions. */
export function useAiSession() {
  const [initialEntries] = useState<ChatEntry[]>(() => {
    const first = loadSessions()[0]
    return first
      ? first.entries.map((e) =>
          e.kind === 'assistant' ? { ...e, streaming: false } : e,
        )
      : []
  })
  const chat = useAiChat(initialEntries)
  const [sessionId, setSessionId] = useState(
    () => loadSessions()[0]?.id ?? newSessionId(),
  )
  const [sessions, setSessions] = useState<StoredSession[]>(() =>
    loadSessions(),
  )

  // The chat on screen, for an answer that settles after the person has
  // moved to another one.
  const shownRef = useRef(sessionId)
  useEffect(() => {
    shownRef.current = sessionId
  }, [sessionId])

  // Leaving a chat while it is being answered: the answer stops, and what
  // came so far is kept with that chat.
  function leaveChat() {
    if (!chat.busy) return
    chat.cancel()
    saveSession(
      chat.entries.map((e) =>
        e.kind === 'assistant' ? { ...e, streaming: false } : e,
      ),
    )
  }

  function startNewChat() {
    leaveChat()
    chat.setEntries([])
    const id = newSessionId()
    shownRef.current = id
    setSessionId(id)
  }

  function restoreSession(session: StoredSession) {
    leaveChat()
    chat.setEntries(
      session.entries.map((e) =>
        e.kind === 'assistant' ? { ...e, streaming: false } : e,
      ),
    )
    shownRef.current = session.id
    setSessionId(session.id)
  }

  function deleteSession(
    id: string,
    e: React.MouseEvent | React.KeyboardEvent,
  ) {
    e.stopPropagation()
    setSessions((prev) => {
      const updated = prev.filter((s) => s.id !== id)
      saveSessions(updated)
      return updated
    })
  }

  // Persists the session as soon as a complete assistant response arrives.
  function saveIfComplete(finalEntries: ChatEntry[]) {
    const hasComplete = finalEntries.some(
      (e) => e.kind === 'assistant' && !e.streaming,
    )
    if (hasComplete) saveSession(finalEntries)
  }

  function saveSession(finalEntries: ChatEntry[]) {
    const firstUser =
      (finalEntries.find((e) => e.kind === 'user') as UserEntry | undefined)
        ?.text ?? ''
    const title = firstUser.slice(0, 70) || 'Chat'
    setSessions((prev) => {
      const without = prev.filter((s) => s.id !== sessionId)
      const updated = [
        {
          id: sessionId,
          title,
          createdAt: new Date().toISOString(),
          entries: finalEntries,
        },
        ...without,
      ].slice(0, MAX_SESSIONS)
      saveSessions(updated)
      return updated
    })
  }

  // What settles after the person opened another chat is that chat's entries,
  // not this one's: saving it here would overwrite this one with them.
  async function sendMessage(text: string) {
    const finalEntries = await chat.sendMessage(text)
    if (shownRef.current === sessionId) saveIfComplete(finalEntries)
  }

  async function resolveAndContinue(resolutions: ResolvedEntry[]) {
    const finalEntries = await chat.resolveAndContinue(resolutions)
    if (finalEntries && shownRef.current === sessionId)
      saveIfComplete(finalEntries)
  }

  return {
    entries: chat.entries,
    busy: chat.busy,
    cancel: chat.cancel,
    sendMessage,
    resolveAndContinue,
    sessions,
    startNewChat,
    restoreSession,
    deleteSession,
  }
}
