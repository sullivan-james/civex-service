import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunRow } from '../../api/workflows'
import { Button, Disclosure } from '../ui'
import { formatTimestamp } from '../../utils/dates'

const plural = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

const useSaving = (run: RunRow, wanted: boolean) =>
  useQuery({
    queryKey: ['run-changes', run.id],
    queryFn: () => runsApi.changes(run.id),
    enabled: wanted,
  })

/** A run waiting for review: what it would save, and Approve / Reject. */
export function ReviewBar({ run }: { run: RunRow }) {
  const qc = useQueryClient()
  const held = run.status === 'review'
  const { data } = useSaving(run, held)
  const done = () => {
    void qc.invalidateQueries({ queryKey: ['run', run.id] })
    void qc.invalidateQueries({ queryKey: ['run-changes', run.id] })
  }
  const approve = useMutation({
    mutationFn: () => runsApi.approve(run.id),
    onSuccess: done,
  })
  const reject = useMutation({
    mutationFn: () => runsApi.reject(run.id),
    onSuccess: done,
  })
  if (!held) return null
  const n = run.held_count ?? data?.held_count ?? 0
  const failed = (approve.error ?? reject.error) as Error | null
  const busy = approve.isPending || reject.isPending
  return (
    <section
      aria-label="Waiting for review"
      className="flex flex-col gap-2 rounded-md border border-attention bg-attention-subtle p-3"
    >
      <p className="text-sm">
        Holds {plural(n, 'change')}, saved only when approved
        {run.held_until && ` (until ${formatTimestamp(run.held_until)})`}.
      </p>
      {data?.held?.length ? (
        <ul className="flex flex-col gap-1 text-sm">
          {data.held.map((h, i) => (
            <li key={i}>
              <span className="font-medium">
                {h.action === 'added'
                  ? 'Adds'
                  : h.action === 'deleted'
                    ? 'Deletes'
                    : 'Changes'}{' '}
                {h.name ?? `a ${h.kind ?? 'record'}`}
              </span>
              {h.fields.length > 0 && (
                <span className="text-fg-muted">
                  {': '}
                  {h.fields.map((f) => f.name).join(', ')}
                  {h.more_fields > 0 && ` and ${h.more_fields} more`}
                </span>
              )}
            </li>
          ))}
        </ul>
      ) : null}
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

/** The changes a run left out because its workflow may not make them. */
export function NotAllowed({ run }: { run: RunRow }) {
  const count = run.not_allowed_count ?? 0
  const { data } = useSaving(run, count > 0)
  if (count === 0) return null
  const list = data?.not_allowed ?? []
  return (
    <Disclosure summary={`Not allowed: ${plural(count, 'change')}`}>
      <ul className="flex flex-col gap-1 p-3 text-sm">
        {list.map((n, i) => (
          <li key={i}>
            <span className="font-medium">
              {n.name ?? n.kind ?? 'A record'}
            </span>{' '}
            <span className="text-fg-muted">{n.reason}</span>
          </li>
        ))}
        {count > list.length && list.length > 0 && (
          <li className="text-fg-muted">
            and {(count - list.length).toLocaleString()} more
          </li>
        )}
      </ul>
    </Disclosure>
  )
}
