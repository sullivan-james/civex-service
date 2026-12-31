import { api } from './client'
import { progressHeaders } from './fileAccess'

export interface Collection {
  id: string
  name: string
  description: string | null
  /** IANA zone datetime values are read and shown in; null = unset. */
  timezone: string | null
  record_count: number
  /** When this collection was soft-deleted. Null means live. */
  deleted_at: string | null
  /** 'local': only this collection's records can reference its records.
   * 'global': records in any collection can. */
  scope: CollectionScope
}

export type CollectionScope = 'local' | 'global'

export const collectionsApi = {
  list: () => api.get<Collection[]>('/collections'),
  get: (name: string) => api.get<Collection>(`/collections/${name}`),
  create: (body: {
    name: string
    description?: string
    timezone?: string
    scope?: CollectionScope
  }) => api.post<Collection>('/collections', body),
  update: (
    name: string,
    body: {
      rename?: string
      description?: string
      timezone?: string
      scope?: CollectionScope
    },
  ) => api.patch<Collection>(`/collections/${name}`, body),
  delete: (name: string, progressId?: string) =>
    api.delete<void>(`/collections/${name}`, progressHeaders(progressId)),
  purge: (name: string, progressId?: string) =>
    api.delete<void>(`/collections/${name}/purge`, progressHeaders(progressId)),
}
