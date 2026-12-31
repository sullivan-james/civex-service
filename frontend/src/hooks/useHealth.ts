import { useQuery, useQueryClient } from '@tanstack/react-query'
import { healthApi } from '../api/health'
import { useToldAction } from './useAction'

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: healthApi.check,
    // A check can take a while on a big project: run it when asked.
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
}

export function useRepair() {
  const qc = useQueryClient()
  return useToldAction(healthApi.repair, {
    said: 'Repaired. A backup was kept.',
    done: (result) => qc.setQueryData(['health'], result.health),
    toastErrors: true,
  })
}
