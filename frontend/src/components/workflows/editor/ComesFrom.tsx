import { useState } from 'react'
import { Button, SegmentedControl, TriggerPopover } from '../../ui'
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
import { findSource, InputSlot, SourceMenu, useSources } from './SourceChooser'

/** What a step uses, each input a slot ("contour: [ table from Read CSV ▾ ]")
 * that opens the grouped menu of what is available; + Add input picks from
 * the same menu and names the input after what was picked. A built-in step
 * has fixed inputs (`specs`); commands choose their own. */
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
  given,
}: {
  /** What civex gives the step itself, said in words (not a slot). */
  given?: string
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
  // One listing for every slot; a slot greys out what is the wrong kind.
  const { data: groups } = useSources(content, scripts, index)
  const names = specs
    ? specs.map((s) => s.name)
    : Object.keys(step.inputs).filter((n) => step.inputs[n])
  const specOf = (n: string) => specs?.find((s) => s.name === n)
  const kindsOf = (n: string) => {
    const t = specOf(n)?.type
    return t === 'table' ? ['table'] : t === 'files' ? ['files'] : undefined
  }
  // An input's name is said only when there is more than one, as a plain label;
  // a commands step's input is always named (the code reads it by that name).
  const label = (n: string) => {
    const spec = specOf(n)
    if (!spec) return n
    return names.length > 1 ? inputLabel(spec) : undefined
  }

  function pick(name: string | null, ref: string) {
    if (ref.startsWith('__children__.')) {
      const schema = ref.slice('__children__.'.length)
      if (!children.some((c) => c.schema === schema))
        onChildren?.([...children, { schema, files: [] }])
      return
    }
    const key =
      name ?? uniqueName(ref.split('.')[1] ?? 'input', Object.keys(step.inputs))
    onChange({ ...step, inputs: { ...step.inputs, [key]: ref } })
  }

  function remove(name: string) {
    const rest = { ...step.inputs }
    delete rest[name]
    onChange({ ...step, inputs: rest })
  }

  return (
    <section aria-label="Gets" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">Gets</h3>
      {given && <p className="text-sm text-fg-muted">{given}</p>}
      {names.map((n) => (
        <InputSlot
          key={n}
          name={label(n)}
          refValue={step.inputs[n] || undefined}
          groups={groups}
          kinds={kindsOf(n)}
          empty={
            specOf(n)
              ? `Choose ${inputLabel(specOf(n)!).toLowerCase()}`
              : 'Choose'
          }
          onPick={(ref) => pick(n, ref)}
          onRemove={specs ? undefined : () => remove(n)}
        />
      ))}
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
                <span className="font-mono text-xs [overflow-wrap:anywhere]">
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
        <TriggerPopover
          label="Add input"
          trigger={({ toggle, open }) => (
            <button
              type="button"
              aria-haspopup="menu"
              aria-expanded={open}
              className="text-sm text-accent"
              onClick={toggle}
            >
              + Add input
            </button>
          )}
        >
          {(close) => (
            <SourceMenu
              groups={groups}
              onPick={(ref) => {
                pick(null, ref)
                close()
              }}
            />
          )}
        </TriggerPopover>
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
          <span className="text-xs">record</span>{' '}
          <span className="text-fg-muted">this {kind}’s fields</span>
        </p>
      )}
      {context.map(([name, from]) => (
        <p key={name} className={line}>
          <span className="font-mono text-xs [overflow-wrap:anywhere]">
            {name}
          </span>{' '}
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
            <span className="font-mono text-xs [overflow-wrap:anywhere]">
              {name}
            </span>{' '}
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

/** How often a commands step runs: once, or once for each row of a table (or
 * file of a set) an earlier step gave, chosen in a slot from the same menu,
 * limited to those; what each run gets is listed. */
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
  const [each, setEach] = useState(!!step.forEach)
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
        value={each || step.forEach ? 'each' : 'once'}
        options={[
          { value: 'once', label: 'Once' },
          { value: 'each', label: 'Once for each…' },
        ]}
        onChange={(v) => {
          setEach(v === 'each')
          if (v === 'once') onChange({ ...step, forEach: undefined })
        }}
      />
      {(each || step.forEach) && (
        <InputSlot
          name={kind === 'files' ? 'Each file in' : 'Each row of'}
          refValue={step.forEach}
          groups={groups}
          kinds={['table', 'files']}
          empty="Choose a table or files"
          onPick={(ref) => onChange({ ...step, forEach: ref })}
        />
      )}
      {step.forEach && gets.length > 0 && (
        <p className="text-xs text-fg-muted">
          Each run gets <code>{gets.join(', ')}</code>
        </p>
      )}
    </section>
  )
}
