import { useAsked } from './useAsked'
import { useQuery } from '@tanstack/react-query'
import { ApiError } from '../api/client'
import { dbApi } from '../api/db'
import { useAction } from './useAction'

const KEY = ['db', 'status']

export function useDbStatus() {
  return useQuery({
    queryKey: KEY,
    queryFn: dbApi.getStatus,
  })
}

export const useMigrateDb = () => useAction(dbApi.migrate, { reload: [KEY] })

/** Another database: everything the app has cached came from the old one. */
export const useSetDbUrl = () => useAction(dbApi.setUrl, { reload: [[]] })

export const useSetupDockerDb = () =>
  useAction(dbApi.setupDocker, { reload: [KEY] })

export const useTeardownDockerDb = () =>
  useAction(dbApi.teardownDocker, { reload: [KEY] })

export function useDbSummary() {
  return useQuery({
    queryKey: ['db', 'summary'],
    queryFn: dbApi.getSummary,
  })
}

export function useDbMoves() {
  return useQuery({
    queryKey: ['db', 'moves'],
    queryFn: dbApi.listMoves,
  })
}

export const useTestConnection = () => useAction(dbApi.testConnection)

export const usePreflightMove = () => useAction(dbApi.preflightMove)

export const useStartMove = () => useAction(dbApi.startMove)

/** Polls a running move every half second, and stops once it has ended, or the
 * server knows of no such move (it was restarted). */
export const useMoveJob = (id: string | null) =>
  useAsked(['db', 'move'], id, dbApi.getMove, {
    refetchInterval: (query) =>
      (query.state.data && query.state.data.status !== 'running') ||
      (query.state.error instanceof ApiError &&
        query.state.error.status === 404)
        ? false
        : 500,
  })

export const useCancelMove = () => useAction(dbApi.cancelMove)

/** After a move or a revert the project is on a different database, so
 * everything the app has cached came from the old one. */
export const useRevertMove = () => useAction(dbApi.revertMove, { reload: [[]] })
