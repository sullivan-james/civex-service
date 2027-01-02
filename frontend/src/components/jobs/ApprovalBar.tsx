import type { ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunApproval, type RunRow } from '../../api/workflows'
import { Button, Problem } from '../ui'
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

/** A run that waits for a person: what it waits on, then Approve / Reject. */
export function DecisionBar({
  run,
  label,
  children,
}: {
  run: RunRow
  label: string
  children: ReactNode
}) {
  const qc = useQueryClient()
  // Not over until the run has been read again, or Approve and Reject could be
  // pressed a second time; refused too, since someone else may have decided.
  const onSettled = () => {
    void qc.invalidateQueries({ queryKey: ['run-changes', run.id] })
    return qc.invalidateQueries({ queryKey: ['run', run.id] })
  }
  const approve = useMutation({
    mutationFn: () => runsApi.approve(run.id),
    onSettled,
  })
  const reject = useMutation({
    mutationFn: () => runsApi.reject(run.id),
    onSettled,
  })
  const failed = (approve.error ?? reject.error) as Error | null
  const busy = approve.isPending || reject.isPending
  return (
    <section
      aria-label={label}
      className="flex flex-col gap-2 rounded-md border border-attention bg-attention-subtle p-3"
    >
      {children}
      <Problem of={failed} />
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

/** A run waiting for approval to run: nothing of it has run yet. */
export function ApprovalBar({ run }: { run: RunRow }) {
  if (run.status !== 'approval' || !run.approval) return null
  return (
    <DecisionBar run={run} label="Waiting for approval to run">
      <p className="text-sm font-medium">Waiting for approval to run</p>
      <ApprovalFacts approval={run.approval} />
    </DecisionBar>
  )
}
