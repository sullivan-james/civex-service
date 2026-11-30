import { useState, type MutableRefObject } from 'react'
import { Button, Disclosure, Input, Select } from '../../ui'
import type { DraftStep } from '../../../utils/workflowModel'
import { useSources } from './SourceChooser'

/** What a commands step gives. Results are found, not declared by hand: a run
 * lists what was written to `$CIVEX_OUT` and keeps it as an output; here they
 * can be renamed or removed. Ways to write each kind are behind Examples. */
export function RunStepWiring({
  step,
  fileFields,
  insertRef,
  content,
  scripts,
  kind,
  onChange,
}: {
  /** For what the last Try says this step gave and did to records. */
  content: string
  scripts: Record<string, string>
  kind: string
  /** The file fields of the record, for "a file on the record". */
  fileFields: { value: string; label: string }[]
  insertRef: MutableRefObject<((text: string) => void) | null>
  step: DraftStep
  onChange: (step: DraftStep) => void
}) {
  const run = step.run!
  const { data: groups } = useSources(content, scripts, 999)
  const mine = groups?.find((g) => g.id === step.id)
  const writes = mine?.writes
  const set = (outputs: string[]) =>
    onChange({ ...step, run: { ...run, outputs } })
  return (
    <section aria-label="Results" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">
        Results
      </h3>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>Save results in</span>
        <code className="text-xs">$CIVEX_OUT</code>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => void navigator.clipboard?.writeText('$CIVEX_OUT')}
        >
          Copy
        </Button>
      </div>
      {run.outputs.length === 0 ? (
        <p className="text-sm text-fg-muted">
          Run this step to see its results
        </p>
      ) : (
        run.outputs.map((name, i) => (
          <div key={name} className="flex items-center gap-2">
            <Input
              size="sm"
              aria-label="Result name"
              className="w-40 font-mono"
              value={name}
              onChange={(e) =>
                set(run.outputs.map((n, j) => (j === i ? e.target.value : n)))
              }
            />
            <code className="min-w-0 flex-1 truncate text-xs text-fg-muted">
              {mine?.entries.find((e) => e.name === name)?.preview ??
                `$CIVEX_OUT/${name}`}
            </code>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => insertRef.current?.(`"$CIVEX_OUT/${name}"`)}
            >
              Insert
            </Button>
            <Button
              size="sm"
              variant="ghost"
              aria-label={`Remove ${name}`}
              onClick={() => set(run.outputs.filter((_, j) => j !== i))}
            >
              Remove
            </Button>
          </div>
        ))
      )}
      <Disclosure summary="Examples">
        <div className="p-3">
          <AddGive
            fileFields={fileFields}
            insertRef={insertRef}
            onName={(name) =>
              run.outputs.includes(name)
                ? undefined
                : set([...run.outputs, name])
            }
          />
        </div>
      </Disclosure>
    </section>
  )
}

type Kind = 'file' | 'table' | 'value' | 'files' | 'update'

/** The line a commands step uses to give each kind of thing, to put in the
 * commands: each is its own name in `$CIVEX_OUT`. */
export const giveLine = (kind: Kind, name: string) =>
  kind === 'update'
    ? `printf '{"%s": {"${name}": "<value>"}}' "$CIVEX_RECORD_ID" > "$CIVEX_OUT/set.json"`
    : kind === 'file'
      ? `civex file put "$CIVEX_RECORD_ID" ${name} <path>`
      : kind === 'table'
        ? `<command> > "$CIVEX_OUT/${name}.csv"`
        : kind === 'files'
          ? `mkdir -p "$CIVEX_OUT/${name}" && cp <files> "$CIVEX_OUT/${name}/"`
          : `echo <value> > "$CIVEX_OUT/${name}"`

/** One kind of thing to give, with the exact line for it and a button to put
 * the line in the commands. */
function AddGive({
  fileFields,
  insertRef,
  onName,
}: {
  fileFields: { value: string; label: string }[]
  insertRef: MutableRefObject<((text: string) => void) | null>
  onName: (name: string) => void
}) {
  const [kind, setKind] = useState<Kind | ''>('')
  const [name, setName] = useState('')
  const ok = kind !== '' && /^[A-Za-z_][\w-]*$/.test(name)
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <Select
          size="sm"
          aria-label="Give"
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as Kind | '')
            setName('')
          }}
        >
          <option value="">Give something…</option>
          <option value="file">A file on the record</option>
          <option value="table">A table, then Save as records</option>
          <option value="update">Update fields directly</option>
          <option value="value">A value</option>
          <option value="files">Files</option>
        </Select>
        {kind === 'file' ? (
          <Select
            size="sm"
            aria-label="File field"
            value={name}
            onChange={(e) => setName(e.target.value)}
          >
            <option value="">Field…</option>
            {fileFields.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </Select>
        ) : (
          kind !== '' && (
            <Input
              size="sm"
              aria-label="Name"
              className="w-32 font-mono"
              placeholder="name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          )
        )}
      </div>
      {ok && (
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate text-xs">
            {giveLine(kind as Kind, name)}
          </code>
          <Button
            size="sm"
            onClick={() => {
              insertRef.current?.(giveLine(kind as Kind, name))
              if (kind !== 'file' && kind !== 'update') onName(name)
              setKind('')
              setName('')
            }}
          >
            Insert
          </Button>
        </div>
      )}
    </div>
  )
}
