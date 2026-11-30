import { useState } from 'react'
import { CheckRow, Field, Input, MultiPick, Select } from '../../ui'
import {
  WEEKDAYS,
  readRepeat,
  writeRepeat,
  type Repeat,
} from '../../../utils/cron'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'

const two = (n: number) => String(n).padStart(2, '0')

function TimeInput({
  hour,
  minute,
  onChange,
}: {
  hour: number
  minute: number
  onChange: (hour: number, minute: number) => void
}) {
  return (
    <Input
      size="sm"
      type="time"
      aria-label="Time (UTC)"
      value={`${two(hour)}:${two(minute)}`}
      onChange={(e) => {
        const [h, m] = e.target.value.split(':').map(Number)
        if (!Number.isNaN(h) && !Number.isNaN(m)) onChange(h, m)
      }}
    />
  )
}

/** How often a schedule starts it: a plain choice, or the cron text. */
function Repeats({
  cron,
  onChange,
  error,
}: {
  cron: string
  onChange: (cron: string) => void
  error?: string
}) {
  const read = readRepeat(cron)
  // "Other…" stays chosen while its text is typed, even when the text
  // happens to match one of the plain choices.
  const [other, setOther] = useState(read.kind === 'custom')
  const r: Repeat = other ? { kind: 'custom', text: cron } : read
  const set = (next: Repeat) => onChange(writeRepeat(next))
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Every">
          <Select
            size="sm"
            value={r.kind}
            onChange={(e) => {
              const kind = e.target.value as Repeat['kind']
              setOther(kind === 'custom')
              if (kind === 'hourly') set({ kind, minute: 0 })
              else if (kind === 'daily') set({ kind, hour: 3, minute: 0 })
              else if (kind === 'weekly')
                set({ kind, day: 1, hour: 3, minute: 0 })
              else set({ kind, text: cron })
            }}
          >
            <option value="hourly">hour</option>
            <option value="daily">day</option>
            <option value="weekly">week</option>
            <option value="custom">other…</option>
          </Select>
        </Field>
        {r.kind === 'weekly' && (
          <Field label="On">
            <Select
              size="sm"
              value={r.day}
              onChange={(e) => set({ ...r, day: Number(e.target.value) })}
            >
              {WEEKDAYS.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </Select>
          </Field>
        )}
        {(r.kind === 'daily' || r.kind === 'weekly') && (
          <Field label="At (UTC)">
            <TimeInput
              hour={r.hour}
              minute={r.minute}
              onChange={(hour, minute) => set({ ...r, hour, minute })}
            />
          </Field>
        )}
        {r.kind === 'hourly' && (
          <Field label="Minutes past (UTC)">
            <Input
              size="sm"
              type="number"
              min={0}
              max={59}
              value={r.minute}
              onChange={(e) =>
                set({ ...r, minute: Math.min(59, Number(e.target.value) || 0) })
              }
            />
          </Field>
        )}
        {r.kind === 'custom' && (
          <Field label="Schedule (UTC)" error={error}>
            <Input
              size="sm"
              className="font-mono"
              value={r.text}
              placeholder="0 3 * * *"
              onChange={(e) => onChange(e.target.value)}
            />
          </Field>
        )}
      </div>
      {r.kind !== 'custom' && error && (
        <p className="text-xs text-danger">{error}</p>
      )}
    </div>
  )
}

/** 1 · When: what starts the workflow. By hand is always there; the others
 * start it by themselves. */
export function WhenSection({
  draft,
  kind,
  fieldOptions,
  warnAllFields,
  problems,
  onChange,
}: {
  draft: WorkflowDraft
  /** What a record is called. */
  kind: string
  fieldOptions: { value: string; label: string }[]
  /** It changes records itself, so it should say which fields to watch. */
  warnAllFields: boolean
  problems: Problems
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  return (
    <div className="space-y-2">
      <p className="text-sm text-fg-muted">
        You can always start it by hand. It can also start by itself:
      </p>
      <CheckRow
        compact
        checked={draft.onCreated}
        disabled={!draft.schema}
        onChange={(on) => onChange({ onCreated: on })}
        title={`When a ${kind} is added`}
      />
      <CheckRow
        compact
        checked={draft.onUpdated}
        disabled={!draft.schema}
        onChange={(on) => onChange({ onUpdated: on })}
        title={`When a ${kind} changes`}
      >
        <MultiPick
          label="Fields to watch"
          options={fieldOptions}
          value={draft.watchFields}
          onChange={(watchFields) => onChange({ watchFields })}
        />
        {warnAllFields && draft.watchFields.length === 0 && (
          <p className="text-xs text-attention">
            It changes records itself, so watching every field can start it
            again by its own save. Choose the fields it should react to.
          </p>
        )}
      </CheckRow>
      <CheckRow
        compact
        checked={draft.schedule !== null}
        onChange={(on) =>
          onChange(
            on
              ? {
                  schedule: {
                    cron: '0 3 * * *',
                    records: !!draft.schema,
                    where: null,
                    limit: null,
                  },
                  runsOn: 'server',
                }
              : { schedule: null },
          )
        }
        title="On a schedule"
      />
      {draft.schedule && (
        <div className="rounded-md border border-border p-3">
          <Repeats
            cron={draft.schedule.cron}
            error={problems.cron}
            onChange={(cron) =>
              onChange({ schedule: { ...draft.schedule!, cron } })
            }
          />
          {problems.host && (
            <p className="mt-2 text-xs text-danger">{problems.host}</p>
          )}
        </div>
      )}
      {problems.when && <p className="text-xs text-danger">{problems.when}</p>}
    </div>
  )
}
