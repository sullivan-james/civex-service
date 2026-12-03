import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { remoteApi } from '../../api/remote'
import type { RunRow } from '../../api/workflows'
import { Button } from '../ui'
import { ApprovalFacts } from '../jobs/ApprovalBar'
import { useHasFeature } from '../../hooks/useFeatures'

/** What waits on the server for the person this computer belongs to: runs to
 * approve before they run, and runs holding changes to save. Draws nothing
 * when there are none, or the server can't be asked. */
export function ServerReviews() {
  const has = useHasFeature()
  const dial = has('remote_dial')
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ['server-reviews'],
    queryFn: remoteApi.reviews,
    enabled: dial,
    refetchInterval: 60_000,
  })
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      remoteApi.decideReview(id, approve),
    onSettled: () => qc.invalidateQueries({ queryKey: ['server-reviews'] }),
  })
  if (!dial || !data?.length) return null
  return (
    <section aria-label="Reviews" className="mb-4 flex flex-col gap-2">
      <h2 className="text-sm font-semibold">Reviews</h2>
      <ul className="flex flex-col gap-2">
        {data.map((r) => (
          <ReviewRow
            key={r.id}
            run={r}
            busy={decide.isPending}
            onDecide={(approve) => decide.mutate({ id: r.id, approve })}
          />
        ))}
      </ul>
      {decide.error && (
        <p role="alert" className="text-sm text-danger">
          {(decide.error as Error).message}
        </p>
      )}
    </section>
  )
}

function ReviewRow({
  run,
  busy,
  onDecide,
}: {
  run: RunRow
  busy: boolean
  onDecide: (approve: boolean) => void
}) {
  const toRun = run.status === 'approval'
  return (
    <li className="flex flex-col gap-1 rounded-md border border-attention bg-attention-subtle p-3">
      <p className="text-sm font-medium">
        {run.workflow}:{' '}
        {toRun
          ? 'waiting for approval to run'
          : `${run.held_count ?? 0} changes waiting to be saved`}
      </p>
      {toRun && run.approval && <ApprovalFacts approval={run.approval} />}
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="primary"
          disabled={busy}
          onClick={() => onDecide(true)}
        >
          Approve
        </Button>
        <Button
          size="sm"
          variant="danger"
          disabled={busy}
          onClick={() => onDecide(false)}
        >
          Reject
        </Button>
      </div>
    </li>
  )
}
