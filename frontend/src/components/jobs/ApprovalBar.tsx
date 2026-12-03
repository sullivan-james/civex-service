import { useMutation, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunApproval, type RunRow } from '../../api/workflows'
import { Button } from '../ui'
import { formatTimestamp } from '../../utils/dates'

/** Its internet access, in words. */
function networkText(network: string | null): string | null {
  if (!network || network === 'none') return null
  if (network === 'full') return 'Full internet'
  if (network === 'setup') return 'Internet while setting up'
  return `Internet: only ${network}`
}

/** Who caused a run and what it would get, one line each. */
export function ApprovalFacts({ approval }: { approval: RunApproval }) {
  const net = networkText(approval.network)
  return (
    <ul className="flex flex-col gap-0.5 text-sm">
      {approval.caused_by.length > 0 && (
        <li>Caused by {approval.caused_by.join(', ')}</li>
      )}
      {approval.secrets.length > 0 && (
        <li>Secrets: {approval.secrets.join(', ')}</li>
      )}
      {net && <li>{net}</li>}
      {approval.until && (
        <li className="text-fg-muted">
          Expires {formatTimestamp(approval.until)}
        </li>
      )}
    </ul>
  )
}

/** A run waiting for approval to run: nothing of it has run yet. */
export function ApprovalBar({ run }: { run: RunRow }) {
  const qc = useQueryClient()
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['run', run.id] })
  }
  const approve = useMutation({
    mutationFn: () => runsApi.approve(run.id),
    onSuccess: done,
  })
  const reject = useMutation({
    mutationFn: () => runsApi.reject(run.id),
    onSuccess: done,
  })
  if (run.status !== 'approval' || !run.approval) return null
  const failed = (approve.error ?? reject.error) as Error | null
  const busy = approve.isPending || reject.isPending
  return (
    <section
      aria-label="Waiting for approval to run"
      className="flex flex-col gap-2 rounded-md border border-attention bg-attention-subtle p-3"
    >
      <p className="text-sm font-medium">Waiting for approval to run</p>
      <ApprovalFacts approval={run.approval} />
      {failed && (
        <p role="alert" className="text-sm text-danger">
          {failed.message}
        </p>
      )}
      {run.can_review && (
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="primary"
            disabled={busy}
            onClick={() => approve.mutate()}
          >
            Approve
          </Button>
          <Button
            size="sm"
            variant="danger"
            disabled={busy}
            onClick={() => reject.mutate()}
          >
            Reject
          </Button>
        </div>
      )}
    </section>
  )
}
