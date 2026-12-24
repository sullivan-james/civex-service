import type { ReactNode } from 'react'
import { counted } from '../../lib/utils'
import { FormDialog, Spinner } from '../ui'

/** Undoing, said before it is done: what would change (`children`, given the
 * plan), what stays as it is and why, then Undo. */
export function UndoPlanDialog<
  P extends { applied: number; left: number; reasons: Reason[] },
>({
  title,
  noun,
  action = 'Undo',
  danger,
  plan,
  failed,
  loading,
  undoing,
  onUndo,
  onClose,
  children,
}: {
  title: string
  /** What `left` counts. */
  noun: string
  action?: string
  danger?: boolean
  plan: P | undefined
  failed: boolean
  loading: boolean
  undoing: boolean
  onUndo: () => void
  onClose: () => void
  children: (plan: P, nothing: boolean) => ReactNode
}) {
  const nothing = !!plan && plan.applied === 0
  return (
    <FormDialog
      title={title}
      size="md"
      onClose={onClose}
      busy={undoing}
      closable={!undoing}
      className="space-y-3"
      cancel={nothing ? 'Close' : 'Cancel'}
      action={
        !nothing && {
          label: undoing ? 'Undoing…' : action,
          variant: danger ? 'danger' : undefined,
          disabled: !plan || undoing,
          onClick: onUndo,
        }
      }
    >
      {failed ? (
        <p className="text-sm text-danger">
          Could not check what would be undone.
        </p>
      ) : loading || !plan ? (
        <Spinner />
      ) : (
        <>
          {children(plan, nothing)}
          {plan.left > 0 && (
            <div className="space-y-1 text-sm text-fg-muted">
              <p>{counted(plan.left, noun)} stay as they are:</p>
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

type Reason = { record_id: string; reason: string }
