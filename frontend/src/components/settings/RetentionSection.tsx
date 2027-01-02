import { useState } from 'react'
import {
  useRetentionSettings,
  useSetRetention,
} from '../../hooks/useUISettings'
import type { RetentionRequest } from '../../api/retention'
import type { RetentionSettings } from '../../api/settings'
import {
  Button,
  Checkbox,
  ConfirmDialog,
  DateInput,
  ErrorState,
  Field,
  Problem,
  Skeleton,
  Subheading,
  InfoTip,
  TextField,
} from '../ui'
import {
  useForgetPurgedHistory,
  usePurgedHistory,
} from '../../hooks/useRetention'
import { errorMessage } from '../../lib/errors'
import { RetentionCleanUpDialog } from './RetentionCleanUpDialog'

const isDays = (text: string) =>
  Number.isInteger(Number(text)) && Number(text) >= 1

/** A period being chosen: so many days, or forever. */
function usePeriod(saved: number | null, start: string) {
  const [forever, setForever] = useState(saved === null)
  const [days, setDays] = useState(saved ? String(saved) : start)
  return {
    forever,
    setForever,
    days,
    setDays,
    valid: forever || isDays(days),
    value: forever ? null : Number(days),
  }
}

/** A period in days, or forever when the box is ticked. */
function KeepFor({
  label,
  foreverLabel,
  info,
  period,
}: {
  label: string
  foreverLabel: string
  info: string
  period: ReturnType<typeof usePeriod>
}) {
  return (
    <div className="flex flex-wrap items-end gap-4">
      <TextField
        label={label}
        info={info}
        type="number"
        min={1}
        className="w-28"
        value={period.days}
        disabled={period.forever}
        invalid={!period.valid}
        onValue={(v) => period.setDays(v)}
        aria-label={`${label}, days`}
      />
      <Field label={foreverLabel} layout="inline">
        <Checkbox
          checked={period.forever}
          onChange={(e) => period.setForever(e.target.checked)}
        />
      </Field>
    </div>
  )
}

function RetentionForm({ settings }: { settings: RetentionSettings }) {
  const save = useSetRetention()
  const [restorable, setRestorable] = useState(
    String(settings.purge_after_days),
  )
  const [auto, setAuto] = useState(settings.auto_purge_deleted)
  const audit = usePeriod(settings.audit_days, '90')
  const runs = usePeriod(settings.run_days, '90')
  const values = usePeriod(settings.values_days, '365')
  const valid = isDays(restorable) && audit.valid && runs.valid && values.valid
  const next: RetentionSettings = {
    purge_after_days: Number(restorable),
    auto_purge_deleted: auto,
    audit_days: audit.value,
    run_days: runs.value,
    values_days: values.value,
  }
  const dirty = JSON.stringify(next) !== JSON.stringify(settings)

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <Subheading>Deleted items</Subheading>
        <div className="flex flex-wrap items-end gap-4">
          <TextField
            label="Restorable for (days)"
            info="How long a deleted collection, schema or record can be restored."
            type="number"
            min={1}
            className="w-28"
            value={restorable}
            invalid={!isDays(restorable)}
            onValue={setRestorable}
          />
          <Field
            label="Delete them for good when cleaning up"
            info="Off: deleted items stay until you delete them. On: a clean-up permanently deletes whatever was deleted longer ago than this."
            layout="inline"
          >
            <Checkbox
              checked={auto}
              onChange={(e) => setAuto(e.target.checked)}
            />
          </Field>
        </div>
      </div>

      <div className="space-y-3">
        <Subheading>Change history</Subheading>
        <KeepFor
          label="Keep history for (days)"
          foreverLabel="Keep history forever"
          info="Older entries are removed by a clean-up, except those about things that can still be restored."
          period={audit}
        />
        <KeepFor
          label="Keep details of changes for (days)"
          foreverLabel="Keep details forever"
          info="After this, a change to a record still shows who made it and when, but not what the values were, and it can't be undone. Checked daily."
          period={values}
        />
      </div>

      <div className="space-y-3">
        <Subheading>Workflow runs and logs</Subheading>
        <KeepFor
          label="Keep runs and logs for (days)"
          foreverLabel="Keep runs and logs forever"
          info="Finished runs and their step logs older than this are removed by a clean-up. A run that is waiting or running is never removed."
          period={runs}
        />
      </div>

      <Problem of={save.error} />
      <Button
        size="sm"
        disabled={!valid || !dirty || save.isPending}
        onClick={() => save.mutate(next)}
      >
        {save.isPending ? 'Saving…' : 'Save'}
      </Button>
    </div>
  )
}

/** A full date as `DateInput` gives it (anything else is still being typed). */
const isDay = (date: string) => /^\d{4}-\d{2}-\d{2}$/.test(date)

const startOfDay = (date: string) =>
  date ? new Date(`${date}T00:00:00`).toISOString() : null

function CleanUp({ settings }: { settings: RetentionSettings }) {
  const [request, setRequest] = useState<RetentionRequest | null>(null)
  const [deleted, setDeleted] = useState('')
  const [history, setHistory] = useState('')
  const [runs, setRuns] = useState('')
  const hasSettings =
    settings.auto_purge_deleted ||
    settings.audit_days !== null ||
    settings.run_days !== null ||
    settings.values_days !== null

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Subheading>Apply these settings</Subheading>
        <Button
          size="sm"
          disabled={!hasSettings}
          onClick={() => setRequest({ from_settings: true })}
        >
          Clean up now…
        </Button>
        {!hasSettings && (
          <p className="text-xs text-fg-muted">
            Everything is kept forever, so there is nothing to apply.
          </p>
        )}
      </div>

      <div className="space-y-3">
        <Subheading>Delete everything before a date</Subheading>
        <div className="flex flex-wrap items-end gap-4">
          <Field label="Deleted items, deleted before">
            <DateInput value={deleted} onChange={setDeleted} />
          </Field>
          <Field label="Change history before">
            <DateInput value={history} onChange={setHistory} />
          </Field>
          <Field label="Workflow runs before">
            <DateInput value={runs} onChange={setRuns} />
          </Field>
          <Button
            size="sm"
            variant="danger"
            disabled={
              (!deleted && !history && !runs) ||
              [deleted, history, runs].some((d) => d !== '' && !isDay(d))
            }
            onClick={() =>
              setRequest({
                deleted_before: startOfDay(deleted),
                audit_before: startOfDay(history),
                runs_before: startOfDay(runs),
              })
            }
          >
            Preview…
          </Button>
        </div>
      </div>

      {request && (
        <RetentionCleanUpDialog
          request={request}
          onClose={() => setRequest(null)}
        />
      )}
    </div>
  )
}

/** Records permanently deleted before that also removed their history: their
 * entries are deleted, leaving one tombstone each. Shown only when there are
 * any, which is never once permanent deletes clean up after themselves. */
function PurgedHistory() {
  const { data } = usePurgedHistory()
  const [confirming, setConfirming] = useState(false)
  const forget = useForgetPurgedHistory(() => setConfirming(false))
  if (!data || data.entries === 0) return null
  return (
    <div className="space-y-2">
      <Subheading>History of permanently deleted records</Subheading>
      <p className="text-sm text-fg-muted">
        {data.entries.toLocaleString()} history{' '}
        {data.entries === 1 ? 'entry still holds' : 'entries still hold'} the
        values of records that were permanently deleted.
        <InfoTip>
          Permanently deleting a record now removes its history and leaves only
          a note that it was deleted.
        </InfoTip>
      </p>
      <Button size="sm" variant="danger" onClick={() => setConfirming(true)}>
        Delete that history…
      </Button>
      {confirming && (
        <ConfirmDialog
          title="Delete history of deleted records"
          body={`Delete ${data.entries.toLocaleString()} history entries about records that no longer exist? Each record keeps a single note that it was permanently deleted. This cannot be undone.`}
          confirmLabel="Delete history"
          variant="danger"
          typedConfirmationValue="delete"
          isPending={forget.isPending}
          error={forget.error}
          onConfirm={() => forget.mutate()}
          onClose={() => setConfirming(false)}
        />
      )}
    </div>
  )
}

export default function RetentionSection() {
  const { data: settings, error } = useRetentionSettings()
  if (!settings && error) return <ErrorState message={errorMessage(error)} />
  if (!settings) return <Skeleton className="h-9 w-40" />
  return (
    <div className="space-y-8">
      <RetentionForm key={JSON.stringify(settings)} settings={settings} />
      <hr className="border-border" />
      <CleanUp settings={settings} />
      <PurgedHistory />
    </div>
  )
}
