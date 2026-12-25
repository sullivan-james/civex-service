import { KEEP, useAsked } from './useAsked'
import { useQuery } from '@tanstack/react-query'
import {
  fileImportsApi,
  type FileImportSpec,
  type ImportJob,
} from '../api/fileImports'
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
export const useImportJob = <R>(id: string | null) =>
  useAsked(['file-imports', 'job'], id, fileImportsApi.job<R>, {
    refetchInterval: (q) =>
      (q.state.data as ImportJob<R> | undefined)?.status === 'running'
        ? 1000
        : false,
  })

/** What an import's folders so far make of a scan. */
export const useFolderLook = (scan: string, spec: FileImportSpec) =>
  useAsked(
    ['file-imports', 'look', scan],
    spec,
    async (about) => ({
      ...(await fileImportsApi.look(scan, about)),
      // The rows its answer counts by.
      tree: about.tree ?? {},
    }),
    { ...KEEP, retry: false },
  )

/** The scanned folder to look through, and where its files go. */
export const useFolderView = (
  scan: string,
  about: { spec: FileImportSpec; opened: string[]; show: string },
) =>
  useAsked(
    ['file-imports', 'view', scan],
    about,
    ({ spec, opened, show }) => fileImportsApi.view(scan, spec, opened, show),
    { ...KEEP, retry: false },
  )

/** What a preview holds, asked again while it is on the page: it is changed
 * on a page of its own inside this one. */
export const usePreviewState = (id: string | null) =>
  useAsked(['file-imports', 'preview'], id, fileImportsApi.previewState, {
    ...KEEP,
    refetchInterval: 2000,
  })

export function useImportRun(id: string) {
  return useQuery({
    queryKey: ['file-imports', 'run', id],
    queryFn: () => fileImportsApi.run(id),
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 2000 : false),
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
