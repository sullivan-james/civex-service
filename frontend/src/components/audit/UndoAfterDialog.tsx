import { counted } from '../../lib/utils'
import { useRevertAfter, useRevertAfterPlan } from '../../hooks/useAudit'
import type { AuditEventQuery } from '../../api/audit'
import { formatTimestamp } from '../../utils/dates'
import { FormDialog, Spinner } from '../ui'

/** Roll back to a point: everything written after this line, by anyone and
 * narrowed by the page's filters, is undone as one new event. Edits made
 * since are overwritten, so it says how much that is before anything happens. */
export function UndoAfterDialog({
  anchor,
  when,
  query,
  onClose,
}: {
  anchor: string
  when: string
  query: AuditEventQuery
  onClose: () => void
}) {
  const { data: plan, error, isLoading } = useRevertAfterPlan(anchor, query)
  const undo = useRevertAfter(onClose)
  const nothing = !!plan && plan.applied === 0
  const narrowed = !!(query.filter || query.search)

  return (
    <FormDialog
      title="Undo everything after this"
      size="md"
      onClose={onClose}
      busy={undo.isPending}
      closable={!undo.isPending}
      className="space-y-3"
      cancel={nothing ? 'Close' : 'Cancel'}
      action={
        !nothing && {
          label: undo.isPending ? 'Undoing…' : 'Undo everything after',
          variant: 'danger',
          disabled: !plan || undo.isPending,
          onClick: () => undo.mutate({ anchor, query }),
        }
      }
    >
      {error ? (
        <p className="text-sm text-danger">
          Could not check what would be undone.
        </p>
      ) : isLoading || !plan ? (
        <Spinner />
      ) : (
        <>
          <p className="text-sm text-fg">
            {nothing
              ? 'Nothing after this can be undone.'
              : `${counted(plan.applied, 'change')} to ${counted(plan.records, 'record')} (${counted(plan.fields, 'field')}) go back to how they were at ${formatTimestamp(when)}.`}
            {narrowed && ' Only changes matching the filters count.'}
          </p>
          {!nothing && (
            <p className="text-sm text-fg">
              {plan.conflicts > 0
                ? `${counted(plan.conflicts, 'change')} were edited again since: those later edits are overwritten.`
                : 'Later edits by anyone are overwritten.'}
            </p>
          )}
          {plan.not_undone.length > 0 && (
            <div className="space-y-1 text-sm text-fg-muted">
              <p>Not undone:</p>
              <ul className="list-disc pl-5">
                {plan.not_undone.map((u) => (
                  <li key={`${u.kind}-${u.action}`}>
                    {counted(u.count, u.kind)} {u.action}d
                  </li>
                ))}
              </ul>
            </div>
          )}
          {plan.left > 0 && (
            <div className="space-y-1 text-sm text-fg-muted">
              <p>{counted(plan.left, 'change')} stay as they are:</p>
              <ul className="list-disc pl-5">
                {plan.reasons.slice(0, 5).map((r) => (
                  <li key={r.record_id}>{r.reason}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </FormDialog>
  )
}
