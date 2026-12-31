import { countOf } from '../../lib/utils'
import { useRestoreAll, useRestoreAllPlan } from '../../hooks/useRestore'
import { useProgressId, useProgressWatch } from '../../hooks/useStagingProgress'
import { FormDialog, Button, StagingProgress } from '../ui'

/** Undo a bulk delete as the one thing it was: a record and everything beneath
 * it (or whatever else that one delete took) comes back together, parent
 * first, without finding each part. Says what comes back before doing it. */
export function RestoreBatchDialog({
  batchId,
  onClose,
  onChoose,
}: {
  batchId: string
  onClose: () => void
  /** Open the delete's contents to pick which records to bring back, instead
   * of all of them. */
  onChoose?: () => void
}) {
  const planId = useProgressId(batchId)
  const {
    data: plan,
    error,
    isLoading,
  } = useRestoreAllPlan({ batch: batchId }, true, planId)
  const planStage = useProgressWatch(planId, isLoading)
  const doId = useProgressId('restore')
  const restore = useRestoreAll(onClose, doId)
  const doStage = useProgressWatch(doId, restore.isPending)
  const nothing = !!plan && plan.things === 0

  return (
    <FormDialog
      title="Restore everything this delete took"
      size="md"
      onClose={onClose}
      busy={restore.isPending}
      closable={!restore.isPending}
      className="space-y-3"
      cancel={nothing ? 'Close' : 'Cancel'}
      extra={
        !nothing &&
        onChoose && (
          <Button onClick={onChoose} disabled={restore.isPending}>
            Choose which…
          </Button>
        )
      }
      action={
        !nothing && {
          label: restore.isPending ? 'Restoring…' : 'Restore all',
          disabled: !plan || restore.isPending,
          onClick: () =>
            restore.mutate({ query: { batch: batchId }, planKey: plan?.key }),
        }
      }
    >
      {error ? (
        <p role="alert" className="text-sm text-danger">
          Could not check what would come back.
        </p>
      ) : isLoading || !plan ? (
        <StagingProgress progress={planStage} />
      ) : nothing ? (
        <p className="text-sm text-fg">
          Nothing from this delete is still deleted.
        </p>
      ) : (
        <>
          <p className="text-sm text-fg">
            {[
              plan.collections > 0 && countOf(plan.collections, 'collection'),
              plan.schemas > 0 && countOf(plan.schemas, 'schema'),
              plan.fields > 0 && countOf(plan.fields, 'field'),
              plan.records > 0 && countOf(plan.records, 'record'),
            ]
              .filter(Boolean)
              .join(', ')}{' '}
            come back, {countOf(plan.restores, 'record')} in all, with the
            parent first so everything lands where it was.
          </p>
          {restore.isPending && (
            <StagingProgress progress={doStage} fallback="Restoring" />
          )}
          {plan.blocked > 0 && (
            <p className="text-sm text-fg-muted">
              {plan.blocked.toLocaleString()} stay deleted: something they
              belong to is deleted and was not part of this delete.
            </p>
          )}
        </>
      )}
    </FormDialog>
  )
}
