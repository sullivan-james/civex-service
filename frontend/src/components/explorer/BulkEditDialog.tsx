import { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  selectionBody,
  type BulkEditPlan,
  type BulkEditRequest,
  type RecordSelection,
} from '../../api/records'
import type { Schema } from '../../api/schemas'
import { useBulkEditPlan } from '../../hooks/useRecords'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { errorMessage } from '../../lib/errors'
import { pluralise } from '../../lib/utils'
import { displayLabel } from '../../utils/naming'
import { bulkEditableFields } from '../../utils/bulkEdit'
import { FieldChanges } from '../records/FieldChanges'
import {
  changesOf,
  firstRows,
  type ChangeRow,
} from '../records/fieldChangeRows'
import { editRecords } from './bulkEditFlow'
import {
  Button,
  FormError,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Spinner,
} from '../ui'
import { useToast } from '../ui/ToastProvider'

/** Set (or clear) one or more fields on every chosen record at once: the
 * rows ticked, or all N the list matches. Each value is entered with the
 * field's own input; the server's plan (how many change, how many already
 * hold it, which can't and why, how many workflow runs would start) is asked
 * again as the choices settle, and Change is offered only when something
 * would. */
export function BulkEditDialog({
  selection,
  count,
  listed,
  onClose,
  onDone,
}: {
  selection: RecordSelection
  /** How many records are chosen, for the title. */
  count: number
  /** The kind of record listed: its own fields are the ones offered. */
  listed: Schema
  onClose: () => void
  onDone: () => void
}) {
  const fields = useMemo(() => bulkEditableFields(listed), [listed])
  const byName = useMemo(
    () => new Map(fields.map((f) => [f.name, f])),
    [fields],
  )
  const [rows, setRows] = useState<ChangeRow[]>(() =>
    firstRows(fields.slice(0, 1)),
  )
  const changes = changesOf(rows, byName)
  // Compared by what it says, not by identity: a body is made each render.
  const bodyKey = changes
    ? JSON.stringify({ ...selectionBody(selection), changes })
    : ''
  const settledKey = useDebouncedValue(bodyKey, 300)
  const settled = useMemo<BulkEditRequest | null>(
    () => (settledKey ? JSON.parse(settledKey) : null),
    [settledKey],
  )
  const plan = useBulkEditPlan(settled)
  const toast = useToast()
  const qc = useQueryClient()
  const kind = displayLabel(listed.name, listed.label)
  const current = settledKey === bodyKey
  const canApply = !!plan.data?.can_apply && current

  /** The edit runs as a job (the status bar shows how far it has got, and
   * can stop it), so the dialog is done as soon as it is asked for. */
  function confirm() {
    if (!settled) return
    void editRecords({ toast, qc, problem: () => undefined }, settled).then(
      onDone,
    )
    onClose()
  }

  return (
    <Modal onClose={onClose} size="md">
      <ModalHeader onClose={onClose}>
        Edit {pluralise(count, kind.toLowerCase())}
      </ModalHeader>
      <ModalBody>
        <div className="space-y-4">
          {fields.length === 0 && (
            <p className="text-sm text-fg-muted">
              A {kind} has no fields of its own that can be set here.
            </p>
          )}
          <FieldChanges
            fields={fields}
            rows={rows}
            onRows={setRows}
            clearable
          />
          <PlanText
            waiting={!bodyKey}
            loading={!plan.data}
            stale={!current || plan.isFetching}
            error={plan.error}
            plan={plan.data}
          />
        </div>
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose}>Cancel</Button>
        <Button onClick={confirm} disabled={!canApply}>
          {plan.data?.changing && current
            ? `Change ${plan.data.changing.toLocaleString()}`
            : 'Change'}
        </Button>
      </ModalFooter>
    </Modal>
  )
}

function PlanText({
  waiting,
  loading,
  stale,
  error,
  plan,
}: {
  waiting: boolean
  loading: boolean
  stale: boolean
  error: unknown
  plan: BulkEditPlan | undefined
}) {
  if (waiting)
    return (
      <p className="text-sm text-fg-muted">
        Choose a value to see what the edit would do.
      </p>
    )
  if (error) return <FormError message={errorMessage(error)} />
  if (loading || !plan)
    return (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Working out what would change…
      </p>
    )
  return (
    <div
      className={`space-y-2 text-sm ${stale ? 'opacity-60' : ''}`}
      data-testid="bulk-edit-plan"
    >
      <p>
        {plan.changing > 0
          ? `${pluralise(plan.changing, 'record')} would change.`
          : 'Nothing would change.'}
        {plan.unchanged > 0 &&
          ` ${pluralise(plan.unchanged, 'record')} already ${plan.unchanged === 1 ? 'has' : 'have'} ${plan.fields.length === 1 ? 'this value' : 'these values'}.`}
      </p>
      {plan.skipped > 0 && (
        <div className="space-y-1">
          <p className="text-attention">
            {pluralise(plan.skipped, 'record')} can't take{' '}
            {plan.fields.length === 1 ? 'it' : 'them'} and will be left as{' '}
            {plan.skipped === 1 ? 'it is' : 'they are'}:
          </p>
          <ul className="max-h-32 list-disc space-y-0.5 overflow-auto pl-5 text-fg-muted">
            {plan.skipped_records.slice(0, 20).map((s) => (
              <li key={s.record_id}>
                <span className="text-fg">
                  {s.name ?? s.record_id.slice(0, 8)}
                </span>
                : {s.reason}
              </li>
            ))}
            {plan.skipped > Math.min(20, plan.skipped_records.length) && (
              <li>
                and{' '}
                {(
                  plan.skipped - Math.min(20, plan.skipped_records.length)
                ).toLocaleString()}{' '}
                more
              </li>
            )}
          </ul>
        </div>
      )}
      {plan.runs > 0 && (
        <p className="text-attention" role="status">
          {pluralise(plan.runs, 'workflow run')} would start (
          {plan.workflows.map((w) => `“${w}”`).join(', ')}).
        </p>
      )}
      {plan.runs === 0 && plan.automation_paused && (
        <p className="text-fg-muted">
          Automation is paused, so no workflow runs would start.
        </p>
      )}
    </div>
  )
}
