import { counted } from '../../lib/utils'
import { useState } from 'react'
import { useBatchRevertPlan, useRevertBatch } from '../../hooks/useAudit'
import { FormDialog, Checkbox, Spinner } from '../ui'

/** Undo a bulk edit as the one thing it was: every record it changed gets its
 * old values back, each judged as a single revert would judge it. Says what
 * happens before doing it. */
export function UndoEditDialog({
  batchId,
  title = 'Undo this edit',
  onClose,
}: {
  batchId: string
  title?: string
  onClose: () => void
}) {
  const [force, setForce] = useState(false)
  const { data: plan, error, isLoading } = useBatchRevertPlan(batchId, force)
  const undo = useRevertBatch(onClose)
  const nothing = !!plan && plan.applied === 0

  return (
    <FormDialog
      title={title}
      size="md"
      onClose={onClose}
      busy={undo.isPending}
      closable={!undo.isPending}
      className="space-y-3"
      cancel={nothing ? 'Close' : 'Cancel'}
      action={
        !nothing && {
          label: undo.isPending ? 'Undoing…' : 'Undo',
          disabled: !plan || undo.isPending,
          onClick: () => undo.mutate({ batchId, force }),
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
              ? 'Nothing in this edit can be undone now.'
              : `${counted(plan.applied, 'record')} get their old values back.`}
            {plan.same > 0 &&
              ` ${counted(plan.same, 'record')} already have them.`}
          </p>
          {plan.conflicts > 0 && (
            <label className="flex items-center gap-2 text-sm text-fg">
              <Checkbox
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
              />
              {counted(plan.conflicts, 'record')} were edited again since. Put
              their old values back too
            </label>
          )}
          {plan.left > 0 && (
            <div className="space-y-1 text-sm text-fg-muted">
              <p>{counted(plan.left, 'record')} stay as they are:</p>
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
