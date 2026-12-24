import { useQuery } from '@tanstack/react-query'
import { collectionsApi } from '../api/collections'
import { withProgress } from '../components/files/fileFlows'
import { useToldAction } from './useAction'

export function useCollections() {
  return useQuery({ queryKey: ['collections'], queryFn: collectionsApi.list })
}

export function useCollection(name: string) {
  return useQuery({
    queryKey: ['collections', name],
    queryFn: () => collectionsApi.get(name),
    enabled: !!name,
  })
}

export const useCreateCollection = () =>
  useToldAction(collectionsApi.create, {
    stale: ['collections'],
    said: (created) => `Collection "${created.name}" created`,
  })

export const useUpdateCollection = () =>
  useToldAction(
    (v: { name: string; body: Parameters<typeof collectionsApi.update>[1] }) =>
      collectionsApi.update(v.name, v.body),
    {
      stale: ['collections'],
      said: (updated) => `Collection "${updated.name}" updated`,
    },
  )

export const useDeleteCollection = () =>
  useToldAction(
    (name: string) =>
      withProgress('Deleting records…', (pid) =>
        collectionsApi.delete(name, pid),
      ),
    {
      stale: ['collections'],
      said: (_, name) => `Collection "${name}" moved to Recently Deleted`,
      toastErrors: true,
    },
  )

export const usePurgeCollection = () =>
  useToldAction(
    (name: string) =>
      withProgress('Deleting for good…', (pid) =>
        collectionsApi.purge(name, pid),
      ),
    {
      stale: ['collections'],
      said: (_, name) => `Collection "${name}" permanently deleted`,
      toastErrors: true,
    },
  )
