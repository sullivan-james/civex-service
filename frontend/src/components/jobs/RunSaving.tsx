import { countOf } from '../../lib/utils'
import { DecisionBar } from './ApprovalBar'
import { useQuery } from '@tanstack/react-query'
import { runsApi, type RunRow } from '../../api/workflows'
import { Disclosure, Problem, Spinner } from '../ui'
import { formatTimestamp } from '../../utils/dates'
import { errorMessage } from '../../lib/errors'

const useSaving = (run: RunRow, wanted: boolean) =>
  useQuery({
    queryKey: ['run-changes', run.id],
    queryFn: () => runsApi.changes(run.id),
    enabled: wanted,
  })

/** A run waiting for review: what it would save, and Approve / Reject. */
export function ReviewBar({ run }: { run: RunRow }) {
  const held = run.status === 'review'
  const { data, error, isLoading } = useSaving(run, held)
  if (!held) return null
  const n = run.held_count ?? data?.held_count ?? 0
  return (
    <DecisionBar run={run} label="Waiting for review">
      <p className="text-sm">
        Holds {countOf(n, 'change')}, saved only when approved
        {run.held_until && ` (until ${formatTimestamp(run.held_until)})`}.
      </p>
      {/* What is being approved: said when it can't be shown. */}
      {isLoading && <Spinner />}
      {!data && error && (
        <Problem of={`Can't show the changes: ${errorMessage(error)}`} />
      )}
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
          {n > data.held.length && (
            <li className="text-fg-muted">
              and {(n - data.held.length).toLocaleString()} more
            </li>
          )}
        </ul>
      ) : null}
    </DecisionBar>
  )
}

/** The changes that could not be saved once a held run was approved. */
export function NotAllowed({ run }: { run: RunRow }) {
  const count = run.not_allowed_count ?? 0
  const { data, error } = useSaving(run, count > 0)
  if (count === 0) return null
  const list = data?.not_allowed ?? []
  return (
    <Disclosure summary={`Not saved: ${countOf(count, 'change')}`}>
      {!data && <Problem of={error} className="p-3 text-sm" />}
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
