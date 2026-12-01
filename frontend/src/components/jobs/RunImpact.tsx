import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunChanges } from '../../api/workflows'
import { Button, Checkbox, Spinner } from '../ui'

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

const show = (v: unknown) =>
  v === null || v === undefined || v === ''
    ? '—'
    : typeof v === 'object'
      ? JSON.stringify(v)
      : String(v)

/** "3 added, 12 changed in sample": one line per kind of record. */
function kindLine(k: RunChanges['kinds'][number]): string {
  const parts = [
    k.added && `${k.added.toLocaleString()} added`,
    k.changed && `${k.changed.toLocaleString()} changed`,
    k.deleted && `${k.deleted.toLocaleString()} deleted`,
    k.restored && `${k.restored.toLocaleString()} restored`,
  ].filter(Boolean)
  return `${parts.join(', ')}${k.kind ? ` in ${k.kind}` : ''}`
}

/** Undo the whole run, said before it is done: asks what it would undo first,
 * then does it as one event in history. */
function Undo({ runId }: { runId: string }) {
  const qc = useQueryClient()
  const [asked, setAsked] = useState(false)
  const [force, setForce] = useState(false)
  const plan = useQuery({
    queryKey: ['run-undo', runId, force],
    queryFn: () => runsApi.planUndo(runId, force),
    enabled: asked,
  })
  const undo = useMutation({
    mutationFn: () => runsApi.undo(runId, force),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['run-changes', runId] })
      qc.invalidateQueries({ queryKey: ['records'] })
    },
  })
  if (undo.data)
    return (
      <p role="status" className="text-sm text-fg">
        Undone: {plural(undo.data.applied, 'change')} put back
        {undo.data.left > 0 && `, ${undo.data.left.toLocaleString()} left`}.
      </p>
    )
  if (!asked)
    return (
      <Button size="sm" onClick={() => setAsked(true)}>
        Undo this run
      </Button>
    )
  const p = plan.data
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3 text-sm">
      {plan.error ? (
        <p className="text-danger">{(plan.error as Error).message}</p>
      ) : !p ? (
        <Spinner />
      ) : (
        <>
          <p>
            {p.applied === 0
              ? 'Nothing this run did can be undone now.'
              : `${plural(p.records, 'record')} get their old values back.`}
            {p.left > 0 && ` ${p.left.toLocaleString()} can't be undone.`}
          </p>
          {p.conflicts > 0 && (
            <label className="flex items-center gap-2">
              <Checkbox
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
              />
              {plural(p.conflicts, 'change')} met a later edit. Undo those too
            </label>
          )}
          {undo.error && (
            <p role="alert" className="text-danger">
              {(undo.error as Error).message}
            </p>
          )}
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="danger"
              disabled={p.applied === 0 || undo.isPending}
              onClick={() => undo.mutate()}
            >
              {undo.isPending ? 'Undoing…' : 'Undo'}
            </Button>
            <Button size="sm" onClick={() => setAsked(false)}>
              Keep
            </Button>
          </div>
        </>
      )}
    </div>
  )
}

/** What a run changed: whole counts per kind, the fields it set, the first
 * records with before → after; and undo, when it may be asked. */
export default function RunImpact({
  runId,
  canUndo,
}: {
  runId: string
  canUndo: boolean
}) {
  const { data, error, isLoading } = useQuery({
    queryKey: ['run-changes', runId],
    queryFn: () => runsApi.changes(runId),
  })
  return (
    <section aria-label="What it changed" className="mb-4">
      <h2 className="mb-2 text-sm font-semibold text-fg">What it changed</h2>
      {isLoading ? (
        <Spinner />
      ) : error || !data ? (
        <p className="text-sm text-fg-muted">Could not read what it changed.</p>
      ) : data.total === 0 ? (
        <p className="text-sm text-fg-muted">Nothing.</p>
      ) : (
        <div className="flex flex-col gap-3 text-sm">
          <ul>
            {data.kinds.map((k) => (
              <li key={k.kind ?? ''}>{kindLine(k)}</li>
            ))}
          </ul>
          {data.fields.length > 0 && (
            <p className="text-fg-muted">
              Fields:{' '}
              {data.fields
                .slice(0, 12)
                .map(
                  (f) =>
                    `${f.label}${data.fields_partial ? '' : ` (${f.count.toLocaleString()})`}`,
                )
                .join(', ')}
              {data.fields.length > 12 && ', …'}
            </p>
          )}
          <ul
            aria-label="Records it changed"
            className="divide-y divide-border-muted rounded-md border border-border"
          >
            {data.records.map((r) => (
              <li key={`${r.record_id}-${r.action}`} className="px-3 py-2">
                <div className="flex items-baseline gap-2">
                  <Link
                    to={`/records/${r.record_id}`}
                    className="text-accent hover:underline"
                  >
                    {r.name || r.record_id.slice(0, 8)}
                  </Link>
                  <span className="text-xs text-fg-muted">
                    {r.action}
                    {r.kind ? ` · ${r.kind}` : ''}
                  </span>
                </div>
                {r.fields.length > 0 && (
                  <ul className="mt-1 text-xs text-fg-muted">
                    {r.fields.map((f) => (
                      <li key={f.field} className="truncate">
                        {f.label}: {show(f.before)} → {show(f.after)}
                      </li>
                    ))}
                    {r.more_fields > 0 && (
                      <li>and {plural(r.more_fields, 'more field')}</li>
                    )}
                  </ul>
                )}
              </li>
            ))}
          </ul>
          {data.more_records > 0 && (
            <p className="text-xs text-fg-muted">
              and {plural(data.more_records, 'more change')}
            </p>
          )}
          {canUndo && <Undo runId={runId} />}
        </div>
      )}
    </section>
  )
}
