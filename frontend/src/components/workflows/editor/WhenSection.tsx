import { useState } from 'react'
import { CheckRow, Field, Input, Select } from '../../ui'
import { WatchFields } from './WatchFields'
import {
  WEEKDAYS,
  readRepeat,
  writeRepeat,
  type Repeat,
} from '../../../utils/cron'
import {
  readDraft,
  type DraftAfter,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { afterPlaceProblem, type Problems } from '../../../utils/workflowChecks'
import type { Schema } from '../../../api/schemas'
import { useWorkflow, useWorkflows } from '../../../hooks/useWorkflows'
import { RunsForSection } from './RunsForSection'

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

/** "When another workflow finishes": which one, and whether only when it
 * succeeded. The list is asked for only once the row is ticked. */
function AfterChoice({
  draft,
  after,
  problem,
  onChange,
}: {
  draft: WorkflowDraft
  after: DraftAfter
  problem?: string
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const all = useWorkflows()
  const others = (all.data ?? []).filter((w) => w.name !== draft.name)
  const chosen = others.find((w) => w.name === after.workflow)
  const detail = useWorkflow(chosen?.stem ?? '')
  const read = detail.data ? readDraft(detail.data.content) : null
  const elsewhere = afterPlaceProblem(
    draft,
    read?.ok ? read.draft.runsOn : null,
  )
  return (
    <div className="basis-full space-y-2">
      <Select
        size="sm"
        aria-label="Workflow"
        value={after.workflow}
        onChange={(e) =>
          onChange({ after: { ...after, workflow: e.target.value } })
        }
      >
        {!chosen && (
          <option value={after.workflow}>
            {after.workflow || '— choose a workflow —'}
          </option>
        )}
        {others.map((w) => (
          <option key={w.stem} value={w.name}>
            {w.name}
          </option>
        ))}
      </Select>
      <div className="flex flex-wrap gap-4 text-sm" role="radiogroup">
        {(
          [
            ['succeeded', 'if it succeeded'],
            ['finished', 'either way'],
          ] as const
        ).map(([when, label]) => (
          <label key={when} className="flex items-center gap-1.5">
            <input
              type="radio"
              name="after-when"
              checked={after.when === when}
              onChange={() => onChange({ after: { ...after, when } })}
            />
            {label}
          </label>
        ))}
      </div>
      {(problem || elsewhere) && (
        <p className="text-xs text-danger">{problem || elsewhere}</p>
      )}
    </div>
  )
}

/** Starts when: what starts the workflow. By hand is always there; the
 * others start it by themselves. */
export function WhenSection({
  draft,
  kind,
  schemas,
  fieldOptions,
  warnAllFields,
  problems,
  onChange,
}: {
  draft: WorkflowDraft
  schemas: Schema[]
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
      <CheckRow compact checked disabled onChange={() => {}} title="By hand" />
      <CheckRow
        compact
        checked={draft.onCreated}
        onChange={(on) => onChange({ onCreated: on })}
        title={`When a ${kind} is added`}
      />
      <CheckRow
        compact
        checked={draft.onUpdated}
        onChange={(on) => onChange({ onUpdated: on })}
        title={`When a ${kind} changes`}
      >
        <WatchFields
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
          <p className="mt-2 text-xs text-fg-muted">Times are UTC.</p>
          {problems.host && (
            <p className="mt-2 text-xs text-danger">{problems.host}</p>
          )}
          <div className="mt-3">
            <RunsForSection
              draft={draft}
              schemas={schemas}
              onChange={onChange}
            />
          </div>
        </div>
      )}
      <CheckRow
        compact
        checked={draft.after !== null}
        onChange={(on) =>
          onChange({ after: on ? { workflow: '', when: 'succeeded' } : null })
        }
        title="When another workflow finishes"
      >
        {draft.after && (
          <AfterChoice
            draft={draft}
            after={draft.after}
            problem={problems.after}
            onChange={onChange}
          />
        )}
      </CheckRow>
      {problems.when && <p className="text-xs text-danger">{problems.when}</p>}
    </div>
  )
}
