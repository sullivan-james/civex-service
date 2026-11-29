import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { runsApi, type RunRow } from '../api/workflows'
import { Badge, Page } from '../components/ui'
import { LoadingState } from '../components/ui/States'
import { formatDuration } from '../utils/dbFormat'
import { formatDateTime } from '../utils/dates'

const VARIANT: Record<string, 'success' | 'danger' | 'accent' | 'default'> = {
  completed: 'success',
  failed: 'danger',
  running: 'accent',
}

function Row({ run }: { run: RunRow }) {
  return (
    <tr className="border-t border-border">
      <td className="px-3 py-2 font-mono text-sm">{run.workflow}</td>
      <td className="px-3 py-2">
        <Badge variant={VARIANT[run.status] ?? 'default'}>{run.status}</Badge>
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">{run.trigger}</td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {run.batch_size.toLocaleString()}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {formatDateTime(run.started_at ?? run.created_at)}
      </td>
      <td className="px-3 py-2 text-sm text-fg-muted">
        {formatDuration(run.duration_seconds)}
      </td>
      <td className="px-3 py-2 text-sm">
        {run.url && (
          <a
            href={run.url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-accent hover:underline"
          >
            View run
          </a>
        )}
      </td>
    </tr>
  )
}

/** The Runs page where the host makes the runs: its list, newest first, each
 * run linking to the host's page for it. */
export default function HostedRunsPage() {
  const [params] = useSearchParams()
  const workflow = params.get('workflow') ?? undefined
  const { data, isLoading, error } = useQuery({
    queryKey: ['hosted-runs', workflow],
    queryFn: () => runsApi.list(workflow),
    refetchInterval: 5000,
  })
  return (
    <Page
      title="Runs"
      loading={isLoading ? <LoadingState /> : undefined}
      error={error instanceof Error ? error.message : undefined}
    >
      {data && data.length === 0 ? (
        <p className="text-sm text-fg-muted">No runs yet.</p>
      ) : (
        <table className="w-full text-left">
          <thead className="text-xs text-fg-muted">
            <tr>
              {[
                'Workflow',
                'Status',
                'Started by',
                'Records',
                'Started',
                'Took',
                '',
              ].map((h) => (
                <th key={h} className="px-3 py-2 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((r) => (
              <Row key={r.id} run={r} />
            ))}
          </tbody>
        </table>
      )}
    </Page>
  )
}
