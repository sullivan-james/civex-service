import { useQuery } from '@tanstack/react-query'
import { fileAccessApi } from '../api/fileAccess'
import { useAction } from './useAction'

const EXPORTS = ['file-access', 'exports']

/** The export folders civex made, newest first. */
export function useExports() {
  return useQuery({
    queryKey: EXPORTS,
    queryFn: fileAccessApi.listExports,
  })
}

/** Delete export folders (links or copies; stored files are never touched). */
export const useRemoveExports = () =>
  useAction(fileAccessApi.removeExports, { reload: [EXPORTS] })
