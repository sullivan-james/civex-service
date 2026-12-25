import {
  DUPLICATE_CASES,
  type ImportCheck,
  type ImportJob,
  type Preview,
  type PreviewState,
} from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { formatSize } from '../../utils/storage'
import {
  Button,
  FormError,
  Spinner,
  Subheading,
  Disclosure,
  Options,
  SelectField,
  TextField,
} from '../ui'
import { LevelTable } from './LevelTable'
import { PreviewPane } from './PreviewPane'
import { ALL, aboutTime, stillNeeds, type Plan, readFor } from './plan'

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
  preview,
  state,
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
  preview: ImportJob<Preview> | undefined
  state: PreviewState | undefined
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
          (r) => !r.record_id && stillNeeds(l, r.key, plan.given ?? {}).length,
        )
      : stillNeeds(l, ALL, plan.given ?? {}).length,
  )
  const made = preview?.status === 'done' ? preview.result : null
  // What is still needed is filled in on the preview, where there is one of
  // the whole folder; else here, a level at a time.
  const byPreview = !!made && !made.limited
  const lacking = byPreview ? !!state?.missing.length : incomplete
  const blocked =
    !check ||
    preview?.status === 'running' ||
    lacking ||
    check.problems.length > 0 ||
    !plan.name.trim()

  const tables = levels.map((level) => {
    const schema = schemas.find((s) => s.name === level.kind)
    return (
      schema && (
        <LevelTable
          key={level.kind}
          level={level}
          schema={schema}
          collection={plan.collection}
          names={names}
          given={plan.given ?? {}}
          read={readFor(plan, level.kind)}
          onGiven={(given, again) =>
            (again || made ? onAgain : onPlan)({ ...plan, given })
          }
        />
      )
    )
  })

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
          {check.left_out > 0 && (
            <Figure label="Skipped, not placed or of other types">
              {check.left_out.toLocaleString()} files
            </Figure>
          )}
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
      <PreviewPane job={preview} state={state} schemas={schemas} />
      {preview?.status === 'failed' && (
        <p className="text-sm text-fg-muted">No preview: {preview.error}</p>
      )}
      {byPreview && levels.length > 0 ? (
        <Disclosure summary="Match with records already there">
          <div className="space-y-3 p-3">{tables}</div>
        </Disclosure>
      ) : (
        tables
      )}
      {check?.warnings.map((w) => (
        <p key={w} className="text-sm text-attention">
          {w}
        </p>
      ))}

      <section className="space-y-2">
        <Subheading>Files already in the collection</Subheading>
        <div className="grid gap-4 sm:grid-cols-3">
          {DUPLICATE_CASES.map((c) => (
            <SelectField
              key={c.id}
              label={c.label}
              value={plan.duplicates[c.id]}
              onValue={(v) =>
                onPlan({
                  ...plan,
                  duplicates: { ...plan.duplicates, [c.id]: v },
                })
              }
            >
              <Options of={c.choices} />
            </SelectField>
          ))}
        </div>
      </section>

      <TextField
        label="Save as"
        info="Run it again on another folder laid out the same way."
        value={plan.name}
        onValue={(v) => onPlan({ ...plan, name: v })}
        className="max-w-md"
      />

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
