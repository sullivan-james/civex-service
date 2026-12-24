import { useQuery } from '@tanstack/react-query'
import { settingsApi } from '../api/settings'
import { useAction } from './useAction'

export function useUISettings() {
  return useQuery({
    queryKey: ['settings', 'ui'],
    queryFn: settingsApi.getUi,
    staleTime: 30_000,
  })
}

export const useSetShowAdvanced = () =>
  useAction(settingsApi.updateUi, { answers: ['settings', 'ui'] })

export function useRetentionSettings() {
  return useQuery({
    queryKey: ['settings', 'retention'],
    queryFn: settingsApi.getRetention,
    staleTime: 30_000,
  })
}

export const useSetRetention = () =>
  useAction(settingsApi.updateRetention, { answers: ['settings', 'retention'] })
