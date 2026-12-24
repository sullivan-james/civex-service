import { useQuery } from '@tanstack/react-query'
import { citationApi } from '../api/citation'
import { useAction } from './useAction'

export function useCitation() {
  return useQuery({ queryKey: ['citation'], queryFn: citationApi.get })
}

export function useCitationLists() {
  return useQuery({
    queryKey: ['citation', 'lists'],
    queryFn: citationApi.lists,
    staleTime: Infinity,
  })
}

export const useUpdateCitation = () =>
  useAction(citationApi.update, { answers: ['citation'] })
