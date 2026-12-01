import { useNavigate } from 'react-router'
import type { RecordSelection } from '../../api/records'
import type { Workflow } from '../../api/workflows'
import { runOnHref, type RunOnState } from '../../utils/runOn'
import { Button, Menu } from '../ui'
import { ChevronDown, Play } from '../ui/icons'

const needsFiles = (wf: Workflow) =>
  Object.values(wf.inputs ?? {}).some((i) => i.type === 'files')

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

/** "Run workflow" for a selection of records: pick a workflow and the Run on…
 * page opens with these records, where the count is said and confirmed. */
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
  const navigate = useNavigate()
  if (workflows.length === 0) return null

  return (
    <Menu
      items={workflows.map((wf) => ({
        label: wf.name,
        icon: Play,
        onClick: () =>
          navigate(runOnHref(wf.stem), {
            state: { selection, count } satisfies RunOnState,
          }),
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
