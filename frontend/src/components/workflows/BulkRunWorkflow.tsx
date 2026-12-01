import { useQueryClient } from '@tanstack/react-query'
import type { RecordSelection } from '../../api/records'
import type { Workflow } from '../../api/workflows'
import { useRunWorkflowOnMany } from '../../hooks/useWorkflows'
import { errorMessage } from '../../lib/errors'
import { Button, Menu, useToast } from '../ui'
import { ChevronDown, Play } from '../ui/icons'
import { noteRunsStarted } from './RunsBar'

const needsFiles = (wf: Workflow) =>
  Object.values(wf.inputs ?? {}).some((i) => i.type === 'files')

/** From this many records on, the menu says how many it will run on. */
const LARGE = 500

/** The workflows that can be run on records of this schema without being given
 * anything per run: the ones for this schema (or for any), and not those that
 * ask for files. */
export function bulkRunnable(
  workflows: Workflow[] | undefined,
  schemaName: string,
): Workflow[] {
  return (workflows ?? []).filter(
    (wf) =>
      (!wf.record_schema || wf.record_schema === schemaName) && !needsFiles(wf),
  )
}

/** "Run workflow" for a selection of records: picking a workflow starts it on
 * them at once, and the bar above the records shows how it goes. */
export function BulkRunWorkflow({
  workflows,
  selection,
  count,
}: {
  workflows: Workflow[]
  selection: RecordSelection
  /** How many records the selection is. */
  count: number
}) {
  const run = useRunWorkflowOnMany()
  const toast = useToast()
  const qc = useQueryClient()
  if (workflows.length === 0) return null

  return (
    <Menu
      items={workflows.map((wf) => ({
        label: wf.name,
        icon: Play,
        disabled: run.isPending,
        hint:
          count >= LARGE
            ? `Runs on ${count.toLocaleString()} records`
            : undefined,
        onClick: () =>
          run.mutate(
            { name: wf.name, selection },
            {
              onSuccess: (r) => {
                const started = r.started ?? []
                const skipped = r.skipped ?? []
                noteRunsStarted([
                  ...started.map((j) => j.id),
                  ...(r.hosted?.id ? [r.hosted.id] : []),
                ])
                void qc.invalidateQueries({ queryKey: ['hosted-runs'] })
                const n = r.records ?? started.length
                if (skipped.length > 0 || n === 0)
                  toast.info(
                    n === 0
                      ? `Nothing started: ${skipped[0]?.reason ?? 'no record it can run on'}`
                      : `Skipped ${skipped.length.toLocaleString()}: ${skipped[0].reason}`,
                  )
              },
              onError: (e) => toast.error(errorMessage(e)),
            },
          ),
      }))}
      trigger={({ toggle, open }) => (
        <Button
          size="sm"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={toggle}
        >
          <Play size={14} aria-hidden="true" />
          {`Run workflow on ${count.toLocaleString()}`}
          <ChevronDown size={14} aria-hidden="true" />
        </Button>
      )}
    />
  )
}
