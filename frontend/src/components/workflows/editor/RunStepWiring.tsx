import { useState, type MutableRefObject } from 'react'
import { Button, Field, Input, MultiPick, Select } from '../../ui'
import { RECORD_SOURCE, type DraftStep } from '../../../utils/workflowModel'
import type { StepFlow } from '../../../utils/workflowFlow'

export interface Candidate {
  ref: string
  label: string
}

/** The outputs the steps before `index` give, to pick from. */
export function earlierOutputs(
  steps: DraftStep[],
  flows: StepFlow[],
  index: number,
  /** The file fields of the record, which a step may get too. */
  recordFiles: { value: string; label: string }[] = [],
): Candidate[] {
  return [
    ...recordFiles.map((f) => ({
      ref: `${RECORD_SOURCE}.${f.value}`,
      label: `${f.label} (this record)`,
    })),
    ...steps.slice(0, index).flatMap((s, j) =>
      flows[j].gives.map((o) => ({
        ref: `${s.id}.${o}`,
        label: `${o} (step ${j + 1})`,
      })),
    ),
  ]
}

/** What a commands step gets from earlier steps, what it repeats over, and
 * what it gives: shown only when there is something to choose. */
export function RunStepWiring({
  step,
  earlier,
  fileFields,
  insertRef,
  onChange,
}: {
  /** The file fields of the record, for "a file on the record". */
  fileFields: { value: string; label: string }[]
  insertRef: MutableRefObject<((text: string) => void) | null>
  step: DraftStep
  earlier: Candidate[]
  onChange: (step: DraftStep) => void
}) {
  const run = step.run!
  const refs = Object.values(step.inputs)
  return (
    <div className="space-y-3">
      {earlier.length > 0 && (
        <MultiPick
          label="Gets from earlier steps"
          options={earlier.map((c) => ({ value: c.ref, label: c.label }))}
          value={refs}
          onChange={(picked) =>
            onChange({
              ...step,
              inputs: Object.fromEntries(
                picked.map((r) => [r.split('.')[1], r]),
              ),
            })
          }
        />
      )}
      {earlier.length > 0 && (
        <Field label="Repeat for each item of">
          <Select
            size="sm"
            value={step.forEach ?? ''}
            onChange={(e) =>
              onChange({ ...step, forEach: e.target.value || undefined })
            }
          >
            <option value="">Run once</option>
            {earlier.map((c) => (
              <option key={c.ref} value={c.ref}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field
        label="Gives"
        info="Names later steps can read. Each is a file, a CSV or a folder of that name in $CIVEX_OUT."
      >
        <NamesInput
          names={run.outputs}
          onChange={(outputs) =>
            onChange({ ...step, run: { ...run, outputs } })
          }
        />
      </Field>
      {run.outputs.map((name) => (
        <div key={name} className="flex items-center gap-2">
          <code className="min-w-0 flex-1 truncate text-xs">
            {`$CIVEX_OUT/${name}`}
          </code>
          <Button
            size="sm"
            onClick={() => insertRef.current?.(`"$CIVEX_OUT/${name}"`)}
          >
            Insert
          </Button>
        </div>
      ))}
      <AddGive
        fileFields={fileFields}
        insertRef={insertRef}
        onName={(name) =>
          run.outputs.includes(name)
            ? undefined
            : onChange({
                ...step,
                run: { ...run, outputs: [...run.outputs, name] },
              })
        }
      />
    </div>
  )
}

type Kind = 'file' | 'table' | 'value' | 'files'

/** The line a commands step uses to give each kind of thing, to put in the
 * commands: each is its own name in `$CIVEX_OUT`. */
export const giveLine = (kind: Kind, name: string) =>
  kind === 'file'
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
          <option value="table">A table</option>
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
              if (kind !== 'file') onName(name)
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

/** Names as typed (so a separator can be typed); the step gets the names. */
function NamesInput({
  names,
  onChange,
}: {
  names: string[]
  onChange: (names: string[]) => void
}) {
  const [text, setText] = useState(names.join(', '))
  const [seen, setSeen] = useState(names)
  // Names added from outside (the commands, a run) show up in the text.
  if (names.join() !== seen.join()) {
    setSeen(names)
    setText(names.join(', '))
  }
  return (
    <Input
      size="sm"
      className="font-mono"
      value={text}
      placeholder="rows, total"
      onChange={(e) => {
        setText(e.target.value)
        const next = e.target.value.split(/[,\s]+/).filter((n) => n !== '')
        setSeen(next)
        onChange(next)
      }}
    />
  )
}
