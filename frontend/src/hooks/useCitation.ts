import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { citationApi, type Citation } from '../api/citation'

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

export function useUpdateCitation() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: Partial<Citation>) => citationApi.update(body),
    onSuccess: (data) => qc.setQueryData(['citation'], data),
  })
}
