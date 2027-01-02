import { useMutation, useQueryClient } from '@tanstack/react-query'
import { fileImportsApi, type ImportRun } from '../../api/fileImports'
import { FolderOpen } from '../../components/ui/icons'
import { useToast } from '../../components/ui/ToastProvider'
import { errorMessage } from '../../lib/errors'
import type { BackgroundTask } from '../../utils/backgroundTasks'
import { formatSize } from '../../utils/storage'
import { useRunningImports } from '../useFileImports'

const TITLES = {
  scan: 'Looking at a folder',
  check: 'Checking an import',
  preview: 'Previewing an import',
  run: 'Bringing in files',
  decide: 'Bringing in files you chose',
  check_drive: 'Checking a tracked drive',
  pick_drive: 'Checking the drive you picked',
  untrack: 'Stopping tracking a folder',
  accept_changes: 'Reading changed files again',
} as const

/** Folder imports going on now, as tasks: a run with how many bytes are
 * copied, with Stop (a stopped run carries on later where it stopped). */
export function useFileImportTasks(): BackgroundTask[] {
  const { data } = useRunningImports()
  // Anything but a list (a server without the route) is no imports.
  const running = Array.isArray(data) ? data : []
  const queryClient = useQueryClient()
  const toast = useToast()
  const stop = useMutation({
    mutationFn: fileImportsApi.stop,
    onError: (e) => toast.error(errorMessage(e)),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: ['file-imports'] }),
  })
  return running.map((job) => {
    const run = job.kind === 'run' ? (job.progress as ImportRun | null) : null
    const task: BackgroundTask = {
      id: `file-import-${job.id}`,
      tone: 'info',
      icon: FolderOpen,
      spinning: !run,
      title: TITLES[job.kind],
      actions: [
        {
          label: 'Stop',
          disabled: stop.isPending,
          onClick: () => stop.mutate(job.id),
        },
        ...(job.run_id
          ? [{ label: 'Details', to: `/import-files/runs/${job.run_id}` }]
          : []),
      ],
    }
    if (run && !run.counted)
      task.detail = `Counting: ${run.total_files.toLocaleString()} files, ${formatSize(run.total_bytes)}`
    else if (run && run.total_bytes > 0)
      task.progress = {
        fraction: Math.min(run.done_bytes / run.total_bytes, 1),
        label: run.spec.keep === 'track' ? 'Read' : 'Copied',
        count: `${formatSize(run.done_bytes)} of ${formatSize(run.total_bytes)}`,
      }
    return task
  })
}
