import { useState, type MutableRefObject } from 'react'
import { Button, Disclosure, Input, Select } from '../../ui'
import type { DraftStep } from '../../../utils/workflowModel'
import { useSources } from './SourceChooser'

/** What a commands step gives. Results are found, not declared by hand: a run
 * lists what was written to `$CIVEX_OUT` and keeps it as an output; here they
 * can be renamed or removed. The line for each kind of result is behind
 * "Lines for giving a result", for steps whose code is shell commands. */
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
    <section aria-label="Gives" className="space-y-2">
      <h3 className="text-xs font-semibold uppercase text-fg-subtle">Gives</h3>
      {run.outputs.length === 0 ? (
        <p className="text-sm text-fg-muted">
          Whatever the code writes as a result is kept by name. Run the step to
          see it here.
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
                'not run yet'}
            </code>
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
      {isShell(run) && (
        <Disclosure summary="Lines for giving a result">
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
      )}
    </section>
  )
}

type Kind = 'file' | 'table' | 'value' | 'files' | 'update' | 'create'

/** Shell commands, or a shell script file: the lines below are shell. */
export const isShell = (run: { file?: string }) =>
  !run.file || /\.(sh|bash)$/.test(run.file)

/** The line a commands step uses to give each kind of thing, to put in the
 * commands. Changes to records are written as changes.json lines by the
 * `civex` helpers (applied by the Apply step); results are each their own
 * name in `$CIVEX_OUT`. `name` is the field, the kind (create) or the
 * result's name. */
export const giveLine = (kind: Kind, name: string) =>
  kind === 'update'
    ? `civex records set "$CIVEX_RECORD_ID" ${name}=<value>`
    : kind === 'file'
      ? `civex file put "$CIVEX_RECORD_ID" ${name} <path>`
      : kind === 'create'
        ? `civex records create ${name} <field>=<value>`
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
          <option value="update">Change a field of the record</option>
          <option value="create">A new record</option>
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
              placeholder={
                kind === 'update'
                  ? 'field'
                  : kind === 'create'
                    ? 'kind'
                    : 'name'
              }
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
              if (kind !== 'file' && kind !== 'update' && kind !== 'create')
                onName(name)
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
