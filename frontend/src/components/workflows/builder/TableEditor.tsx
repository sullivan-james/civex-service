import { useState } from 'react'
import type { Schema } from '../../../api/schemas'
import { filesApi } from '../../../api/files'
import { importsApi, type ImportSheet } from '../../../api/imports'
import { Button, Checkbox, Input, Problem, Select, Options } from '../../ui'
import { FileDropZone } from '../../ui/FileDropZone'
import { errorMessage } from '../../../lib/errors'
import { fieldsWithInherited } from '../../../utils/schemaFields'

/** The Save settings the table editor owns. */
export const TABLE_KEYS = ['columns', 'optional_columns', 'value_maps']

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(String) : []

export interface ValueMapSpec {
  values?: Record<string, string>
  other?: 'keep' | 'empty' | 'skip_row' | 'fail'
}

/** The first choice a value obviously stands for: the same ignoring case, or
 * the one whose first letter it starts with ("yes" -> Y). */
export function suggest(value: string, choices: string[]): string | null {
  const v = value.trim().toLowerCase()
  return (
    choices.find((c) => c.toLowerCase() === v) ??
    choices.find((c) => v !== '' && v.startsWith(c.toLowerCase())) ??
    null
  )
}

/** Each distinct value of a column against the choices of its field, then what
 * to do with any other: the small table behind "Match values". */
function MatchValues({
  distinct,
  choices,
  spec,
  onChange,
}: {
  distinct: [string, number][]
  choices: string[]
  spec?: ValueMapSpec
  onChange: (next: ValueMapSpec) => void
}) {
  const values = spec?.values ?? {}
  return (
    <div className="mt-1 space-y-1 rounded border border-border p-2 text-xs">
      {distinct.map(([v, n]) => {
        const pre = values[v] === undefined ? suggest(v, choices) : null
        const pick = (to: string) =>
          onChange({ ...spec, values: { ...values, [v]: to } })
        return (
          <div key={v} className="flex flex-wrap items-center gap-2">
            <span className="w-24 truncate font-mono">{v || '(blank)'}</span>
            <span className="text-fg-muted">{n}×</span>
            <select
              aria-label={`Value for ${v}`}
              value={values[v] ?? ''}
              onChange={(e) => pick(e.target.value)}
            >
              <option value="">—</option>
              <Options of={choices} />
            </select>
            {/* Only what is chosen is saved, so a guess is offered, not shown
                as if it were chosen. */}
            {pre && (
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Use ${pre} for ${v}`}
                onClick={() => pick(pre)}
              >
                Use {pre}
              </Button>
            )}
          </div>
        )
      })}
      <label className="flex items-center gap-2">
        Anything else
        <select
          aria-label="Anything else"
          value={spec?.other ?? 'fail'}
          onChange={(e) =>
            onChange({
              ...spec,
              other: e.target.value as ValueMapSpec['other'],
            })
          }
        >
          <option value="keep">keep it as it is</option>
          <option value="empty">leave empty</option>
          <option value="skip_row">skip the row</option>
          <option value="fail">stop with an error</option>
        </select>
      </label>
    </div>
  )
}

/** Which column of a table goes in which field, which column is the key, and
 * which may be missing. The columns are those of the last test; before one, a
 * sample file (never saved with the workflow) or a name typed lists them. */
export function TableEditor({
  config,
  schema,
  schemas,
  tested,
  onChange,
}: {
  config: Record<string, unknown>
  /** The kind of record the step saves. */
  schema: Schema | undefined
  schemas: Schema[]
  /** The columns the table had in the last test. */
  tested?: string[]
  onChange: (values: Record<string, unknown>) => void
}) {
  const [sample, setSample] = useState<ImportSheet | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [allColumns, setAllColumns] = useState(false)
  const [matching, setMatching] = useState<string | null>(null)
  // Columns named here before anything shows them.
  const [named, setNamed] = useState<string[]>([])
  const [naming, setNaming] = useState('')
  const mapping = (config.columns ?? {}) as Record<string, string>
  const maps = (config.value_maps ?? {}) as Record<string, ValueMapSpec>
  const key = strings(config.match_on)
  const optional = strings(config.optional_columns)
  const fields = schema ? fieldsWithInherited(schema, schemas, false) : []
  // The values a field takes, if it takes only some.
  const choicesOf = (field: string): string[] | null => {
    let at: Schema | undefined = schema
    while (at) {
      const f = at.fields.find((x) => x.name === field)
      if (f) {
        const c = f.restrictions?.choices
        return Array.isArray(c) ? c.map(String) : null
      }
      at = schemas.find((x) => x.id === at?.parent_id)
    }
    return null
  }
  // The distinct values a column holds in the sample (else those matched
  // already), with how many.
  const distinctOf = (col: string): [string, number][] => {
    const at = sample?.columns.findIndex((c) => c.heading === col) ?? -1
    const counts = new Map<string, number>(
      Object.keys(maps[col]?.values ?? {}).map((v) => [v, 0]),
    )
    for (const r of at >= 0 ? (sample?.rows ?? []) : [])
      // (a short row has nothing there)
      counts.set(r[at] ?? '', (counts.get(r[at] ?? '') ?? 0) + 1)
    return [...counts]
  }
  const mapped = Object.keys(mapping).length > 0
  const columns = [
    ...new Set([
      ...(tested ?? []),
      ...(sample?.columns.map((c) => c.heading) ?? []),
      ...Object.keys(mapping),
      ...named,
    ]),
  ]
  // With no mapping, a column goes in the field of the same name.
  const fieldOf = (col: string) =>
    mapping[col] ?? (!mapped && fields.some((f) => f.name === col) ? col : '')

  function commit(
    next: Record<string, string>,
    nextKey = key,
    nextOpt = optional,
  ) {
    const kept = Object.values(next)
    onChange({
      columns: next,
      match_on: nextKey.filter((k) => kept.includes(k)),
      optional_columns: nextOpt.filter((c) => c in next),
    })
  }
  const all = () =>
    Object.fromEntries(columns.map((c) => [c, fieldOf(c)]).filter(([, f]) => f))

  async function upload(files: File[]) {
    if (!files[0]) return
    setBusy(true)
    setError(null)
    try {
      const sent = await filesApi.uploadBatch([files[0]])
      if (sent.files.length === 0) throw new Error('The file was not received.')
      setSample(
        await importsApi.inspect(sent.files[0].sha256, files[0].name, null),
      )
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      {!tested && (
        <div className="space-y-2">
          <p className="text-sm text-fg-muted">
            Test the steps above to see the columns, or choose a sample file
          </p>
          <FileDropZone
            compact
            accept=".csv,.tsv,.txt,.xlsx,.xlsm,.xls"
            inputLabel="Sample file"
            disabled={busy}
            onFiles={(f) => void upload(f)}
          >
            {busy ? 'Reading…' : 'Choose a sample file'}
          </FileDropZone>
          <Problem of={error} className="text-xs" />
        </div>
      )}
      {columns.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-fg-muted">
              <tr>
                <th className="py-1 pr-2 font-normal">Column</th>
                <th className="py-1 pr-2 font-normal">Goes in</th>
                <th className="py-1 pr-2 font-normal">Key</th>
                <th className="py-1 font-normal">Optional</th>
              </tr>
            </thead>
            <tbody>
              {(allColumns ? columns : columns.slice(0, 6)).map((col) => {
                const field = fieldOf(col)
                const at =
                  sample?.columns.findIndex((c) => c.heading === col) ?? -1
                const values =
                  at >= 0
                    ? sample!.rows
                        .slice(0, 3)
                        .map((r) => r[at])
                        .join(' · ')
                    : ''
                return (
                  <tr key={col} className={field ? '' : 'text-fg-muted'}>
                    <td className="py-1 pr-2 font-mono text-xs">
                      {col}
                      {values && (
                        <span className="block max-w-40 truncate font-sans text-fg-subtle">
                          {values}
                        </span>
                      )}
                    </td>
                    <td className="py-1 pr-2">
                      <Select
                        size="sm"
                        aria-label={`Field for ${col}`}
                        value={field}
                        onValue={(v) => {
                          const next = all()
                          if (v) next[col] = v
                          else delete next[col]
                          commit(next)
                        }}
                      >
                        <option value="">Not saved</option>
                        <Options of={fields} by={(f) => [f.name, f.label]} />
                      </Select>
                      {choicesOf(field) && (
                        <button
                          type="button"
                          className="block text-xs text-accent"
                          aria-expanded={matching === col}
                          onClick={() =>
                            setMatching(matching === col ? null : col)
                          }
                        >
                          Match values
                        </button>
                      )}
                      {matching === col && (
                        <MatchValues
                          distinct={distinctOf(col)}
                          choices={choicesOf(field) ?? []}
                          spec={maps[col]}
                          onChange={(next) =>
                            onChange({ value_maps: { ...maps, [col]: next } })
                          }
                        />
                      )}
                    </td>
                    <td className="py-1 pr-2">
                      <Checkbox
                        aria-label={`${col} is the key`}
                        disabled={!field}
                        checked={!!field && key.includes(field)}
                        onChange={(e) =>
                          commit(
                            all(),
                            e.target.checked
                              ? [...key, field]
                              : key.filter((k) => k !== field),
                          )
                        }
                      />
                    </td>
                    <td className="py-1">
                      <Checkbox
                        aria-label={`${col} is optional`}
                        disabled={!field}
                        checked={optional.includes(col)}
                        onChange={(e) =>
                          commit(
                            all(),
                            key,
                            e.target.checked
                              ? [...optional, col]
                              : optional.filter((c) => c !== col),
                          )
                        }
                      />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      <form
        className="flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          const col = naming.trim()
          if (col && !columns.includes(col)) setNamed([...named, col])
          setNaming('')
        }}
      >
        <Input
          size="sm"
          aria-label="Column name"
          placeholder="Add a column by name"
          className="w-56"
          value={naming}
          onValue={setNaming}
        />
        <Button
          size="sm"
          variant="ghost"
          type="submit"
          disabled={!naming.trim()}
        >
          Add
        </Button>
      </form>
      {columns.length > 6 && (
        <button
          type="button"
          className="text-xs text-accent"
          onClick={() => setAllColumns((a) => !a)}
        >
          {allColumns ? 'Fewer columns' : `+${columns.length - 6} more columns`}
        </button>
      )}
    </div>
  )
}
