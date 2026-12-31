import { DUPLICATE_CASES, type ImportCheck } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { formatSize } from '../../utils/storage'
import {
  Button,
  Field,
  FormError,
  Input,
  Select,
  Spinner,
  Subheading,
} from '../ui'
import { LevelTable } from './LevelTable'
import { ALL, aboutTime, stillNeeds, type Plan } from './plan'

/** Step 3: what the run would do, before anything is copied: how many files,
 * how many bytes, the room for them, what goes to the host, about how long.
 * Then the duplicate choices and a name, saved with the import. */
export function CheckStep({
  plan,
  onPlan,
  onAgain,
  schemas,
  check,
  checking,
  error,
  starting,
  onBack,
  onTry,
  onStart,
}: {
  plan: Plan
  onPlan: (next: Plan) => void
  /** Check again: which records the folders are has changed. */
  onAgain: (next: Plan) => void
  schemas: Schema[]
  check: ImportCheck | null
  checking: boolean
  error: string | null
  starting: boolean
  onBack: () => void
  onTry: () => void
  onStart: () => void
}) {
  const room = check?.room
  const levels = check?.levels ?? []
  const names = new Map(
    levels.flatMap((l) => l.records.map((r) => [r.key, r.name] as const)),
  )
  const incomplete = levels.some((l) =>
    l.records.length
      ? l.records.some(
          (r) => !r.record_id && stillNeeds(l, r.key, plan.given).length,
        )
      : stillNeeds(l, ALL, plan.given).length,
  )
  const blocked =
    !check || incomplete || check.problems.length > 0 || !plan.name.trim()

  return (
    <div className="space-y-6">
      {checking && (
        <p className="flex items-center gap-2 text-sm text-fg-muted">
          <Spinner /> Going through the folder…
        </p>
      )}
      {check && (
        <section className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
          <Figure label="Files">
            {check.files.toLocaleString()} into {plan.collection}
          </Figure>
          <Figure
            label={
              check.track ? 'Read where they are' : 'Copied into Civex storage'
            }
          >
            up to {formatSize(check.bytes)}
          </Figure>
          <Figure label="Takes about">
            {check.estimate_seconds != null
              ? `${aboutTime(check.estimate_seconds)} (drive reads at ${formatSize(check.read_rate)}/s)`
              : 'Not known'}
          </Figure>
          {!check.track && (
            <Figure label="Room">
              {room
                ? `${formatSize(room.connected_bytes)} on drives connected now` +
                  (room.offline.length
                    ? ` · ${formatSize(room.connected_bytes + room.offline_bytes)} with ${room.offline.join(', ')}` +
                      (room.offline_unknown.length ? ' (some unknown)' : '')
                    : '')
                : 'In the project’s bucket'}
            </Figure>
          )}
          <Figure label="Sent to the host">
            {check.sends_to_host_bytes
              ? `up to ${formatSize(check.sends_to_host_bytes)}`
              : 'Nothing'}
          </Figure>
          {check.unfit > 0 && (
            <Figure label="Don’t fit, stay where they are">
              {check.unfit.toLocaleString()} files
              {check.unfit_groups.slice(0, 3).map((g) => (
                <span key={g.reason} className="block text-xs text-fg-muted">
                  {g.files.toLocaleString()}: {g.reason}, e.g.{' '}
                  <span className="font-mono">{g.examples[0]}</span>
                </span>
              ))}
            </Figure>
          )}
        </section>
      )}
      {levels.map((level) => {
        const schema = schemas.find((s) => s.name === level.kind)
        return (
          schema && (
            <LevelTable
              key={level.kind}
              level={level}
              schema={schema}
              collection={plan.collection}
              names={names}
              given={plan.given}
              onGiven={(given, again) =>
                (again ? onAgain : onPlan)({ ...plan, given })
              }
            />
          )
        )
      })}
      {check?.warnings.map((w) => (
        <p key={w} className="text-sm text-attention">
          {w}
        </p>
      ))}

      <section className="space-y-2">
        <Subheading>Files already in the collection</Subheading>
        <div className="grid gap-4 sm:grid-cols-3">
          {DUPLICATE_CASES.map((c) => (
            <Field key={c.id} label={c.label}>
              <Select
                value={plan.duplicates[c.id]}
                onChange={(e) =>
                  onPlan({
                    ...plan,
                    duplicates: { ...plan.duplicates, [c.id]: e.target.value },
                  })
                }
              >
                {c.choices.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </Field>
          ))}
        </div>
      </section>

      <Field
        label="Save as"
        info="Run it again on another folder laid out the same way."
      >
        <Input
          value={plan.name}
          onChange={(e) => onPlan({ ...plan, name: e.target.value })}
          className="max-w-md"
        />
      </Field>

      <FormError message={error ?? (check?.problems.join(' ') || null)} />
      <div className="flex flex-wrap gap-2">
        <Button onClick={onBack}>Back</Button>
        <Button disabled={blocked || starting} onClick={onTry}>
          Try 20 files first
        </Button>
        <Button
          variant="primary"
          disabled={blocked || starting}
          onClick={onStart}
        >
          Start: {check ? check.files.toLocaleString() : ''} files
        </Button>
      </div>
    </div>
  )
}

function Figure({
  label,
  children,
}: {
  label: string
  children: React.ReactNode
}) {
  return (
    <div>
      <div className="text-xs text-fg-muted">{label}</div>
      <div className="text-sm text-fg">{children}</div>
    </div>
  )
}
