import { useQuery } from '@tanstack/react-query'
import { stepsApi } from '../api/steps'

export function useSteps() {
  return useQuery({
    queryKey: ['steps'],
    queryFn: stepsApi.list,
    staleTime: Infinity,
  })
}
