import { countOf } from '../../lib/utils'
import { useState } from 'react'
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { runsApi, type RunChanges } from '../../api/workflows'
import { Button, Checkbox, Spinner, Problem } from '../ui'
import { ChangesSummary, type KindChanges } from '../workflows/ChangesSummary'

/** A run's changes as the editor says them: per kind, with a table's rows. */
export function runKinds(data: RunChanges): KindChanges[] {
  const verb: Record<string, string> = {
    added: 'create',
    created: 'create',
    changed: 'update',
    updated: 'update',
    deleted: 'delete',
    restored: 'restore',
  }
  return data.kinds.map((k) => ({
    kind: k.kind,
    created: k.added,
    updated: k.changed,
    deleted: k.deleted,
    restored: k.restored,
    files: 0,
    fields: data.fields
      .filter((f) => (f.kind ?? k.kind) === k.kind)
      .map((f) => f.label),
    rows: data.records
      .filter((r) => r.kind === k.kind)
      .map((r) => ({
        record: r.record_id,
        name: r.name,
        op: verb[r.action] ?? r.action,
        values: Object.fromEntries(
          r.fields.map((f) => [f.label, { old: f.before, new: f.after }]),
        ),
      })),
  }))
}

/** Undo the whole run, said before it is done: asks what it would undo first,
 * then does it as one event in history. */
export function Undo({ runId }: { runId: string }) {
  const qc = useQueryClient()
  const [asked, setAsked] = useState(false)
  const [force, setForce] = useState(false)
  const plan = useQuery({
    queryKey: ['run-undo', runId, force],
    queryFn: () => runsApi.planUndo(runId, force),
    enabled: asked,
    // Ticking "Undo those too" keeps the box on screen while it is worked out
    // again; Undo waits for the answer.
    placeholderData: keepPreviousData,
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
        Undone: {countOf(undo.data.applied, 'change')} put back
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
  const keep = () => {
    setAsked(false)
    setForce(false)
    undo.reset()
  }
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3 text-sm">
      {plan.error ? (
        <>
          <Problem of={plan.error} className="" />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={plan.isFetching}
              onClick={() => plan.refetch()}
            >
              Try again
            </Button>
            <Button size="sm" onClick={keep}>
              Keep
            </Button>
          </div>
        </>
      ) : !p ? (
        <Spinner />
      ) : (
        <>
          <p>
            {p.applied === 0
              ? 'Nothing this run did can be undone now.'
              : `${countOf(p.records, 'record')} get their old values back.`}
            {p.left > 0 && ` ${p.left.toLocaleString()} can't be undone.`}
          </p>
          {p.conflicts > 0 && (
            <label className="flex items-center gap-2">
              <Checkbox
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
              />
              {countOf(p.conflicts, 'change')} met a later edit. Undo those too
            </label>
          )}
          <Problem of={undo.error} className="" />
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="danger"
              disabled={
                p.applied === 0 || undo.isPending || plan.isPlaceholderData
              }
              onClick={() => undo.mutate()}
            >
              {undo.isPending ? 'Undoing…' : 'Undo'}
            </Button>
            <Button size="sm" disabled={undo.isPending} onClick={keep}>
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
  const { data, error, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['run-changes', runId],
    queryFn: () => runsApi.changes(runId),
  })
  return (
    <section aria-label="What it changed" className="mb-4">
      <h2 className="mb-2 text-sm font-semibold text-fg">What it changed</h2>
      {isLoading ? (
        <Spinner />
      ) : !data ? (
        <div className="flex flex-col items-start gap-2 text-sm">
          <p className="text-fg-muted">Could not read what it changed.</p>
          <Problem of={error} />
          <Button size="sm" disabled={isFetching} onClick={() => refetch()}>
            Try again
          </Button>
        </div>
      ) : data.total === 0 ? (
        <p className="text-sm text-fg-muted">Nothing.</p>
      ) : (
        <div className="flex flex-col gap-3 text-sm">
          <ChangesSummary
            kinds={runKinds(data)}
            past
            linkRecords
            more={data.more_records}
          />
          {canUndo && <Undo runId={runId} />}
        </div>
      )}
    </section>
  )
}
