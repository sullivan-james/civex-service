import { useQuery } from '@tanstack/react-query'
import { settingsApi } from '../api/settings'
import { useAction } from './useAction'

export function useShortcut() {
  return useQuery({
    queryKey: ['settings', 'shortcut'],
    queryFn: settingsApi.getShortcut,
    staleTime: 60_000,
  })
}

export const useCreateShortcut = () =>
  useAction(settingsApi.createShortcut, { answers: ['settings', 'shortcut'] })
