import { useRevertAfter, useRevertAfterPlan } from '../../hooks/useAudit'
import type { AuditEventQuery } from '../../api/audit'
import { formatTimestamp } from '../../utils/dates'
import {
  Button,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Spinner,
} from '../ui'

const n = (count: number, noun: string) =>
  `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`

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
    <Modal onClose={onClose} size="md" dismissible={!undo.isPending}>
      <ModalHeader onClose={undo.isPending ? undefined : onClose}>
        Undo everything after this
      </ModalHeader>
      <ModalBody className="space-y-3">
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
                : `${n(plan.applied, 'change')} to ${n(plan.records, 'record')} (${n(plan.fields, 'field')}) go back to how they were at ${formatTimestamp(when)}.`}
              {narrowed && ' Only changes matching the filters count.'}
            </p>
            {!nothing && (
              <p className="text-sm text-fg">
                {plan.conflicts > 0
                  ? `${n(plan.conflicts, 'change')} were edited again since: those later edits are overwritten.`
                  : 'Later edits by anyone are overwritten.'}
              </p>
            )}
            {plan.not_undone.length > 0 && (
              <div className="space-y-1 text-sm text-fg-muted">
                <p>Not undone:</p>
                <ul className="list-disc pl-5">
                  {plan.not_undone.map((u) => (
                    <li key={`${u.kind}-${u.action}`}>
                      {n(u.count, u.kind)} {u.action}d
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {plan.left > 0 && (
              <div className="space-y-1 text-sm text-fg-muted">
                <p>{n(plan.left, 'change')} stay as they are:</p>
                <ul className="list-disc pl-5">
                  {plan.reasons.slice(0, 5).map((r) => (
                    <li key={r.record_id}>{r.reason}</li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose} disabled={undo.isPending}>
          {nothing ? 'Close' : 'Cancel'}
        </Button>
        {!nothing && (
          <Button
            variant="danger"
            disabled={!plan || undo.isPending}
            onClick={() => undo.mutate({ anchor, query })}
          >
            {undo.isPending ? 'Undoing…' : 'Undo everything after'}
          </Button>
        )}
      </ModalFooter>
    </Modal>
  )
}
