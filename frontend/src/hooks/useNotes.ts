import { useQuery } from '@tanstack/react-query'
import { notesApi } from '../api/notes'
import { useAction } from './useAction'

/** A record's threads, oldest first, resolved ones too, each with its
 * replies. */
export function useNotes(recordId: string | null | undefined) {
  return useQuery({
    queryKey: ['notes', recordId],
    queryFn: () => notesApi.notes(recordId!),
    enabled: !!recordId,
  })
}

/** Add, reply to, change, resolve, reopen or delete a record's notes. Each
 * changes the record (its count of open threads), every list it is in, its
 * notes and history. */
export function useNoteActions(recordId: string) {
  const options = {
    stale: ['records', 'audit', ['record', recordId], ['notes', recordId]],
  }
  return {
    add: useAction((body: string) => notesApi.addNote(recordId, body), options),
    reply: useAction(
      (v: { id: string; body: string }) => notesApi.reply(v.id, v.body),
      options,
    ),
    edit: useAction(
      (v: { id: string; body: string }) => notesApi.editNote(v.id, v.body),
      options,
    ),
    resolve: useAction(
      (v: { id: string; resolved: boolean }) =>
        notesApi.resolveNote(v.id, v.resolved),
      options,
    ),
    remove: useAction((id: string) => notesApi.deleteNote(id), options),
    restore: useAction((id: string) => notesApi.restoreNote(id), options),
  }
}
