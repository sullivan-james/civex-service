import { Link } from 'react-router'
import type { WorkflowJob } from '../../api/workflows'
import { Card, DataTable, type DataTableColumn } from '../ui'
import { useJobsPaged } from '../../hooks/useWorkflows'
import { GLOSSARY, runStatusLabel } from '../../utils/glossary'
import { ago } from '../../utils/syncState'
import { triggerText } from '../../utils/startsText'

const COLUMNS: DataTableColumn<WorkflowJob>[] = [
  {
    key: 'what',
    header: GLOSSARY.what,
    render: (j) => runStatusLabel(j.status),
  },
  { key: 'why', header: GLOSSARY.why, render: (j) => triggerText(j.trigger) },
  { key: 'when', header: 'When', render: (j) => ago(j.created_at) },
]

/** The latest runs of one workflow: what came of each and why it ran. */
export function RecentRuns({ workflow }: { workflow: string }) {
  const { jobs } = useJobsPaged(0, 5, undefined, undefined, { workflow })
  // (before any run, Health says so: no empty table)
  if (jobs.data?.length === 0) return null
  return (
    <Card title="Recent runs">
      <DataTable
        dense
        columns={COLUMNS}
        rows={jobs.data ?? []}
        getRowId={(j) => j.id}
        rowHref={(j) => `/runs/${j.id}`}
        isLoading={jobs.isLoading}
        error={jobs.data ? undefined : jobs.error?.message}
        emptyTitle="Not run yet"
      />
      <p className="mt-2 text-sm">
        <Link
          to={`/runs?workflow=${encodeURIComponent(workflow)}`}
          className="text-accent hover:underline"
        >
          All runs
        </Link>
      </p>
    </Card>
  )
}
