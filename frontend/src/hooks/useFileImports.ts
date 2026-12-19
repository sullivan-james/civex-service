import { useQuery } from '@tanstack/react-query'
import { fileImportsApi, type ImportJob } from '../api/fileImports'
import { useHasFeature } from './useFeatures'

/** Bringing folders in reads this computer's folders: only where the host
 * offers it. */
export function useCanImportFolders(): boolean {
  return useHasFeature()('server_path_import')
}

export function useSavedImports() {
  const offered = useCanImportFolders()
  return useQuery({
    queryKey: ['file-imports', 'saved'],
    queryFn: fileImportsApi.saved,
    enabled: offered,
  })
}

/** A scan, check, run or decision: polled while it runs. */
export function useImportJob<R>(id: string | null) {
  return useQuery({
    queryKey: ['file-imports', 'job', id],
    queryFn: () => fileImportsApi.job<R>(id!),
    enabled: !!id,
    refetchInterval: (q) =>
      (q.state.data as ImportJob<R> | undefined)?.status === 'running'
        ? 1000
        : false,
  })
}

export function useImportRun(id: string) {
  return useQuery({
    queryKey: ['file-imports', 'run', id],
    queryFn: () => fileImportsApi.run(id),
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 2000 : false),
  })
}

export function useImportRuns(saved?: string) {
  const offered = useCanImportFolders()
  return useQuery({
    queryKey: ['file-imports', 'runs', saved ?? ''],
    queryFn: () => fileImportsApi.runs(saved),
    enabled: offered,
  })
}

/** The imports going on now, for the status bar: asked every few seconds
 * only where folders can be brought in. */
export function useRunningImports() {
  const offered = useCanImportFolders()
  return useQuery({
    queryKey: ['file-imports', 'jobs'],
    queryFn: fileImportsApi.jobs,
    enabled: offered,
    refetchInterval: (q) => ((q.state.data ?? []).length ? 2000 : 15000),
  })
}
