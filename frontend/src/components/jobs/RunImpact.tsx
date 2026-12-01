import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { runsApi, type RunChanges } from '../../api/workflows'
import { Button, Checkbox, Spinner } from '../ui'
import { ChangesSummary, type KindChanges } from '../workflows/ChangesSummary'

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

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
