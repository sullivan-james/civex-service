import { useQuery } from '@tanstack/react-query'
import {
  viewsApi,
  type CreateViewBody,
  type UpdateViewBody,
} from '../api/views'
import { useToldAction } from './useAction'

/** Everything a saved view shows up in: its schema's list, the palette's
 * every-filter list. */
const shownIn = (schema: string) => [
  ['views', schema],
  'all-views',
  'dashboard',
]

export function useViews(schemaName: string) {
  return useQuery({
    queryKey: ['views', schemaName],
    queryFn: () => viewsApi.list(schemaName),
    enabled: !!schemaName,
  })
}

/** Every saved view across every schema (the palette's filter search). */
export function useAllViews(enabled = true) {
  return useQuery({
    queryKey: ['all-views'],
    queryFn: viewsApi.listAll,
    enabled,
  })
}

export function useView(schemaName: string, viewName: string) {
  return useQuery({
    queryKey: ['views', schemaName, viewName],
    queryFn: () => viewsApi.get(schemaName, viewName),
    enabled: !!schemaName && !!viewName,
  })
}

export const useCreateView = (schemaName: string) =>
  useToldAction((body: CreateViewBody) => viewsApi.create(schemaName, body), {
    stale: shownIn(schemaName),
    said: (created) => `Filter “${created.name}” saved`,
  })

export const useUpdateView = (schemaName: string, viewName: string) =>
  useToldAction(
    (body: UpdateViewBody) => viewsApi.update(schemaName, viewName, body),
    {
      stale: shownIn(schemaName),
      said: (updated) => `Filter “${updated.name}” saved`,
    },
  )

export const useDeleteView = (schemaName: string) =>
  useToldAction((name: string) => viewsApi.delete(schemaName, name), {
    stale: shownIn(schemaName),
    said: (_, name) => `View "${name}" deleted`,
    toastErrors: true,
  })
