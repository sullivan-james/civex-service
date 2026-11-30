import { useState } from 'react'
import { Button, SegmentedControl } from '../../ui'
import { useQueryClient } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { useSample } from '../Sample'
import type { IOSpec } from '../../../api/steps'
import type {
  DraftChild,
  DraftRun,
  DraftStep,
} from '../../../utils/workflowModel'
import type { Schema } from '../../../api/schemas'
import { displayLabel } from '../../../utils/naming'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { inputLabel } from '../../../utils/pluginSettings'
import {
  findSource,
  SourceCard,
  SourceChooser,
  useSources,
} from './SourceChooser'

/** What a step uses, each read in full ("calls: a table from Step 1 · find ·
 * 18 rows") with the one chooser behind Change and + Add input, and what it
 * repeats over. A built-in step has fixed inputs (`specs`); commands choose
 * their own. */
export function ComesFrom({
  step,
  index,
  content,
  scripts,
  specs,
  kind,
  children = [],
  schemas = [],
  onChildren,
  onChange,
}: {
  /** What a record is called here ("Selection"). */
  kind?: string
  /** The records beneath the record that every step of the workflow is given
   * (`children:`), shown here as inputs; `schemas` name their files. */
  children?: DraftChild[]
  schemas?: Schema[]
  onChildren?: (next: DraftChild[]) => void
  step: DraftStep
  index: number
  content: string
  scripts: Record<string, string>
  /** The inputs of a built-in step; none for commands. */
  specs?: IOSpec[]
  onChange: (step: DraftStep) => void
}) {
  // Which input the chooser is open for: a name, '+' for a new one, or the loop.
  const [open, setOpen] = useState<string | null>(null)
  const want =
    specs?.find((s) => s.name === open)?.type === 'table'
      ? 'table'
      : specs?.find((s) => s.name === open)?.type === 'files'
        ? 'files'
        : null
  const { data: groups } = useSources(content, scripts, index, want)
  const [standIn, setStandIn] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [kindOf, setKindOf] = useState<'table' | 'value'>('table')
  const { id: sample } = useSample()
  const qc = useQueryClient()
  async function sendStandIn(input: string, body: string | null) {
    await workflowsApi.standIn({
      content,
      step: index,
      input,
      kind: kindOf,
      text: body,
      record_id: sample,
    })
    void qc.invalidateQueries({ queryKey: ['workflow-sources'] })
    setStandIn(null)
    setText('')
  }
  const names = specs
    ? specs.map((s) => s.name)
    : Object.keys(step.inputs).filter((n) => step.inputs[n])
  // An input's name is said only when there is more than one, as a plain label.
  const plain = (n: string) => {
    const spec = specs?.find((s) => s.name === n)
    return spec
      ? inputLabel(spec)
      : n.charAt(0).toUpperCase() + n.slice(1).replace(/_/g, ' ')
  }

  function pick(ref: string) {
    if (ref.startsWith('__children__.')) {
      const schema = ref.slice('__children__.'.length)
      if (!children.some((c) => c.schema === schema))
        onChildren?.([...children, { schema, files: [] }])
      setOpen(null)
      return
    }
    const name =
      open === '+' || open === null
        ? uniqueName(ref.split('.')[1], Object.keys(step.inputs))
        : open
    onChange({ ...step, inputs: { ...step.inputs, [name]: ref } })
    setOpen(null)
  }

  return (
    <section aria-label="Inputs" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">Inputs</h3>
      {names.map((n) => {
        const ref = step.inputs[n]
        return (
          <div key={n} className="flex flex-wrap items-center gap-2">
            {ref ? (
              <>
                <SourceCard
                  name={names.length > 1 ? plain(n) : undefined}
                  refValue={ref}
                  groups={groups}
                  onChange={() => setOpen(n)}
                />
                {findSource(groups, ref)?.entry.stand_in ? (
                  <>
                    <span className="rounded border border-attention-muted bg-attention-subtle px-1.5 py-0.5 text-xs">
                      sample input
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => void sendStandIn(n, null)}
                    >
                      Remove
                    </Button>
                  </>
                ) : (
                  !ref.startsWith('__') && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setStandIn(standIn === n ? null : n)}
                    >
                      Use a sample instead
                    </Button>
                  )
                )}
                {standIn === n && (
                  <div className="w-full space-y-2 rounded-md border border-border p-2">
                    <SegmentedControl
                      size="sm"
                      label="Kind of sample"
                      value={kindOf}
                      options={[
                        { value: 'table', label: 'A table (paste CSV)' },
                        { value: 'value', label: 'A value' },
                      ]}
                      onChange={setKindOf}
                    />
                    <textarea
                      aria-label="Sample input"
                      className="h-24 w-full rounded border border-border bg-canvas p-2 font-mono text-xs"
                      placeholder={
                        kindOf === 'table'
                          ? 'number,start,end\n1,0.84,0.94'
                          : 'a value'
                      }
                      value={text}
                      onChange={(e) => setText(e.target.value)}
                    />
                    <Button
                      size="sm"
                      disabled={!text.trim()}
                      onClick={() => void sendStandIn(n, text)}
                    >
                      Use this for my runs
                    </Button>
                  </div>
                )}
              </>
            ) : (
              <Button size="sm" onClick={() => setOpen(n)}>
                Choose{' '}
                {specs?.find((s) => s.name === n)
                  ? inputLabel(specs.find((s) => s.name === n)!).toLowerCase()
                  : n}
              </Button>
            )}
          </div>
        )
      })}
      {!specs &&
        children.map((c) => {
          const child = schemas.find((s) => s.name === c.schema)
          const label = child ? displayLabel(child.name, child.label) : c.schema
          const files = child
            ? fieldsWithInherited(child, schemas, false).filter(
                (f) => f.dtype === 'file' || f.dtype === 'file_list',
              )
            : []
          return (
            <div
              key={c.schema}
              className="space-y-1 rounded-md border bg-canvas px-3 py-2 text-sm"
            >
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs">
                  {c.schema.toLowerCase()}s
                </span>
                <span className="text-fg-muted">
                  this {kind ?? 'record'}’s {label} records · table
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    onChildren?.(children.filter((x) => x.schema !== c.schema))
                  }
                >
                  Remove
                </Button>
              </p>
              {files.length > 0 && (
                <p className="flex flex-wrap gap-3 text-xs">
                  {files.map((f) => (
                    <label key={f.name} className="flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={c.files.includes(f.name)}
                        onChange={(e) =>
                          onChildren?.(
                            children.map((x) =>
                              x.schema === c.schema
                                ? {
                                    ...x,
                                    files: e.target.checked
                                      ? [...x.files, f.name]
                                      : x.files.filter((n) => n !== f.name),
                                  }
                                : x,
                            ),
                          )
                        }
                      />
                      Include their {f.label}
                    </label>
                  ))}
                </p>
              )}
            </div>
          )
        })}
      {!specs && step.run && (
        <RecordInputs run={step.run} kind={kind ?? 'record'} />
      )}
      {!specs &&
        names.length === 0 &&
        children.length === 0 &&
        !step.run?.lookup &&
        !step.run?.context &&
        !step.run?.command.includes('CIVEX_RECORDS') && (
          <p className="text-sm text-fg-muted">Uses nothing yet</p>
        )}
      {!specs && (
        <button
          type="button"
          className="text-sm text-accent"
          onClick={() => setOpen('+')}
        >
          + Use data from the record or an earlier step
        </button>
      )}
      {open !== null && (
        <SourceChooser
          groups={groups}
          onPick={pick}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  )
}

const asText = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v))

/** What a commands step reads of the record beyond `inputs:`: `context:` (values
 * found above the record), `lookup:` (a record, and its file, found by them)
 * and `$CIVEX_RECORDS` (this record's own fields), each in a line. */
function RecordInputs({ run, kind }: { run: DraftRun; kind: string }) {
  const context = Object.entries(run.context ?? {})
  const lookup = Object.entries(run.lookup ?? {})
  const reads =
    context.length > 0 ||
    lookup.length > 0 ||
    run.command.includes('CIVEX_RECORDS')
  if (!reads) return null
  const line = 'rounded-md border bg-canvas px-3 py-2 text-sm'
  return (
    <div className="space-y-1">
      {reads && (
        <p className={line}>
          <span className="font-mono text-xs">$CIVEX_RECORDS</span>{' '}
          <span className="text-fg-muted">this {kind}’s fields</span>
        </p>
      )}
      {context.map(([name, from]) => (
        <p key={name} className={line}>
          <span className="font-mono text-xs">{name}</span>{' '}
          <span className="text-fg-muted">found from {asText(from)}</span>
        </p>
      ))}
      {lookup.map(([name, spec]) => {
        const l = (spec ?? {}) as Record<string, unknown>
        const where = Object.entries((l.where ?? {}) as Record<string, unknown>)
          .map(([k, v]) => `${k} is ${asText(v)}`)
          .join(', ')
        return (
          <p key={name} className={line}>
            <span className="font-mono text-xs">{name}</span>{' '}
            <span className="text-fg-muted">
              {l.file ? `${asText(l.file)} of ` : 'a record of '}
              <b className="font-semibold text-fg">{asText(l.from)}</b>
              {where && ` where ${where}`}
            </span>
          </p>
        )
      })}
    </div>
  )
}

function uniqueName(base: string, taken: string[]): string {
  if (!taken.includes(base)) return base
  for (let n = 2; ; n++)
    if (!taken.includes(`${base}_${n}`)) return `${base}_${n}`
}

const ITEM = { table: 'row of', files: 'file in' } as const

/** How often a commands step runs: once, or once for each row of a table (or
 * file of a set, or item of a list) an earlier step gave. Choosing the second
 * opens the one chooser, limited to those; what each run gets is listed. */
export function HowOften({
  step,
  index,
  content,
  scripts,
  onChange,
}: {
  step: DraftStep
  index: number
  content: string
  scripts: Record<string, string>
  onChange: (step: DraftStep) => void
}) {
  const [open, setOpen] = useState(false)
  const { data: groups } = useSources(content, scripts, index)
  const found = step.forEach ? findSource(groups, step.forEach) : null
  const kind = found?.entry.kind
  const columns = found?.entry.preview?.split('columns ')[1]?.split(', ') ?? []
  const gets =
    kind === 'files'
      ? ['$CIVEX_ITEM_NAME', '$CIVEX_ITEM_PATH']
      : columns.map((c) => `$CIVEX_ITEM_${c.toUpperCase()}`)
  return (
    <section aria-label="How often it runs" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">
        How often it runs
      </h3>
      <SegmentedControl
        size="sm"
        label="How often it runs"
        value={step.forEach ? 'each' : 'once'}
        options={[
          { value: 'once', label: 'Once' },
          {
            value: 'each',
            label: found
              ? `Once for each ${kind && kind in ITEM ? ITEM[kind as keyof typeof ITEM] : 'item of'} ${found.entry.name} (Step ${found.group.step})`
              : 'Once for each…',
          },
        ]}
        onChange={(v) => {
          if (v === 'once') onChange({ ...step, forEach: undefined })
          else setOpen(true)
        }}
      />
      {step.forEach && gets.length > 0 && (
        <p className="text-xs text-fg-muted">
          Each run gets <code>{gets.join(', ')}</code>
        </p>
      )}
      {open && (
        <SourceChooser
          groups={groups}
          kinds={['table', 'files']}
          onPick={(ref) => {
            onChange({ ...step, forEach: ref })
            setOpen(false)
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </section>
  )
}
