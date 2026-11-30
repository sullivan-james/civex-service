import { Link } from 'react-router'
import { Button, Card } from '../ui'
import { useJobsPaged, useRerunJob } from '../../hooks/useWorkflows'

const seconds = (j: {
  started_at: string | null
  finished_at: string | null
}) =>
  j.started_at && j.finished_at
    ? (Date.parse(j.finished_at) - Date.parse(j.started_at)) / 1000
    : null

const duration = (s: number) =>
  s < 60
    ? `${Math.round(s)} s`
    : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`

/** How a workflow is doing, from its latest runs: how many succeeded and how
 * long one takes, what its saves changed, and the run that failed last. */
export function WorkflowHealth({ workflow }: { workflow: string }) {
  const { jobs } = useJobsPaged(0, 20, undefined, undefined, { workflow })
  const rerun = useRerunJob()
  const done = (jobs.data ?? []).filter(
    (j) => j.status === 'completed' || j.status === 'failed',
  )
  if (done.length === 0)
    return (
      <Card title="Health">
        <p className="text-sm text-fg-muted">
          Not run yet. Run it on a record to see how it does.
        </p>
      </Card>
    )
  const ok = done.filter((j) => j.status === 'completed')
  const times = ok
    .map(seconds)
    .filter((t): t is number => t !== null)
    .sort((a, b) => a - b)
  const changed = ok.flatMap((j) => j.affected_records ?? [])
  const created = changed.filter((r) => r.action === 'created').length
  const failed = done.find((j) => j.status === 'failed')
  return (
    <>
      <Card title="Health">
        <p className="text-sm">
          {Math.round((ok.length / done.length) * 100)}% succeeded
          {times.length > 0 &&
            ` · typically ${duration(times[Math.floor(times.length / 2)])}`}
          <span className="text-fg-muted"> · last {done.length} runs</span>
        </p>
      </Card>
      {changed.length > 0 && (
        <Card title="What it changed">
          <p className="text-sm">
            {created} created · {changed.length - created} updated in the last{' '}
            {done.length} runs
          </p>
        </Card>
      )}
      {failed && (
        <Card title="Needs attention">
          <div className="space-y-2 text-sm">
            <code className="block whitespace-pre-wrap text-xs text-danger">
              {(failed.error ?? 'The run failed').split('\n')[0]}
            </code>
            <div className="flex items-center gap-3">
              <Link to={`/runs/${failed.id}`} className="text-accent">
                See the run
              </Link>
              <Button
                size="sm"
                disabled={rerun.isPending}
                onClick={() => rerun.mutate(failed.id)}
              >
                Re-run
              </Button>
            </div>
          </div>
        </Card>
      )}
    </>
  )
}
