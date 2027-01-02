import { UndoPlanDialog } from './UndoPlanDialog'
import { countOf } from '../../lib/utils'
import { useState } from 'react'
import { useBatchRevertPlan, useRevertBatch } from '../../hooks/useAudit'
import { Checkbox } from '../ui'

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
  const {
    data: plan,
    error,
    isLoading,
    isPlaceholderData,
  } = useBatchRevertPlan(batchId, force)
  const undo = useRevertBatch(onClose)

  return (
    <UndoPlanDialog
      title={title}
      noun="record"
      plan={plan}
      failed={error}
      loading={isLoading || isPlaceholderData}
      undoing={undo.isPending}
      error={undo.error}
      onUndo={() => undo.mutate({ batchId, force })}
      onClose={onClose}
    >
      {(plan, nothing) => (
        <>
          <p className="text-sm text-fg">
            {nothing
              ? 'Nothing in this edit can be undone now.'
              : `${countOf(plan.applied, 'record')} get their old values back.`}
            {plan.same > 0 &&
              ` ${countOf(plan.same, 'record')} already have them.`}
          </p>
          {plan.conflicts > 0 && (
            <label className="flex items-center gap-2 text-sm text-fg">
              <Checkbox
                checked={force}
                disabled={undo.isPending}
                onChange={(e) => setForce(e.target.checked)}
              />
              {countOf(plan.conflicts, 'record')} were edited again since. Put
              their old values back too
            </label>
          )}
        </>
      )}
    </UndoPlanDialog>
  )
}
