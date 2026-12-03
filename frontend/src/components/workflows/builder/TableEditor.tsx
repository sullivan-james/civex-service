import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { useSample } from '../Sample'
import type { Schema } from '../../../api/schemas'
import { filesApi } from '../../../api/files'
import { importsApi, type ImportSheet } from '../../../api/imports'
import { Button, Checkbox, Input, Select } from '../../ui'
import { FileDropZone } from '../../ui/FileDropZone'
import { RecordSearchPicker } from '../../records/RecordSearchPicker'
import { useRecord } from '../../../hooks/useRecords'
import { errorMessage } from '../../../lib/errors'
import { fieldsWithInherited } from '../../../utils/schemaFields'

/** The step settings the table editor owns. */
export const TABLE_KEYS = [
  'field_mapping',
  'match_on',
  'optional_columns',
  'delimiter',
  'delimiters',
  'merge_delimiters',
]

const SEPARATORS = [
  { value: ',', label: 'Comma' },
  { value: '\t', label: 'Tab' },
  { value: ';', label: 'Semicolon' },
  { value: '|', label: 'Pipe' },
  { value: ' ', label: 'Space' },
]

const strings = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(String) : []
const mapOf = (v: unknown): Record<string, string> =>
  v && typeof v === 'object' && !Array.isArray(v)
    ? (v as Record<string, string>)
    : {}

interface FileRef {
  sha256: string
  filename: string
}
const isFile = (v: unknown): v is FileRef =>
  !!v &&
  typeof v === 'object' &&
  'sha256' in v &&
  'filename' in v &&
  typeof (v as FileRef).sha256 === 'string'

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
        return (
          <label key={v} className="flex items-center gap-2">
            <span className="w-24 truncate font-mono">{v || '(blank)'}</span>
            <span className="text-fg-muted">{n}×</span>
            <select
              aria-label={`Value for ${v}`}
              value={values[v] ?? pre ?? ''}
              onChange={(e) =>
                onChange({
                  ...spec,
                  values: { ...values, [v]: e.target.value },
                })
              }
            >
              <option value="">—</option>
              {choices.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            {pre && <span className="text-fg-subtle">suggested</span>}
          </label>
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
          <option value="empty">leave empty</option>
          <option value="skip_row">skip the row</option>
          <option value="fail">stop with an error</option>
        </select>
      </label>
    </div>
  )
}

/** Which column of a table goes in which field, which column is the key, and
 * which may be missing. A sample file (a record's, or one chosen only here)
 * lists the columns; it is not saved with the workflow. */
export function TableEditor({
  config,
  schema,
  schemas,
  recordKind,
  parts,
  content,
  scripts,
  index,
  onChange,
}: {
  /** The workflow's YAML, the step number (from 0) and the scripts being
   * edited: the columns come from what the last Try kept for this step's table. */
  content: string
  scripts: Record<string, string>
  index: number
  /** What this step has to say of the table: how it is split into columns
   * (a step that reads one), which column goes in which field (one that saves). */
  parts: { split: boolean; fields: boolean }
  config: Record<string, unknown>
  /** The kind of record the step saves. */
  schema: Schema | undefined
  schemas: Schema[]
  /** The kind of record the workflow runs on, to take a sample file from. */
  recordKind: string
  onChange: (values: Record<string, unknown>) => void
}) {
  const { id: sampleId } = useSample()
  const [picked, setSample] = useState<ImportSheet | null>(null)
  // The table the step gets, as the last Try left it: no sample file needed.
  const kept = useQuery({
    queryKey: ['workflow-input-columns', content, index, scripts, sampleId],
    queryFn: () =>
      workflowsApi.inputColumns({
        content,
        step: index,
        scripts,
        record_id: sampleId,
      }),
    enabled: parts.fields && !!content,
    retry: false,
    staleTime: 10_000,
  })
  const cols = kept.data?.columns ?? null
  const fromTry: ImportSheet | null = cols
    ? {
        filename: kept.data?.source ?? '',
        sheets: [],
        sheet: null,
        columns: cols.map((c) => ({
          heading: c.heading,
          label: c.heading,
          key: c.heading,
          dtype: 'string',
          blanks: 0,
        })),
        rows: Array.from(
          { length: Math.max(...cols.map((c) => c.values.length), 0) },
          (_, r) => cols.map((c) => c.values[r] ?? ''),
        ),
        total: kept.data?.rows ?? 0,
        delimiters: [],
      }
    : null
  const sample = picked ?? fromTry
  const [ref, setRef] = useState<FileRef | null>(null)
  const chosen =
    config.delimiters === undefined ? null : strings(config.delimiters)
  const split = chosen ?? []
  // What a sample file was split on, when nothing is chosen.
  const found = (picked?.delimiters ?? [])
    .map((d) => SEPARATORS.find((x) => x.value === d)?.label ?? d)
    .join(', ')
  const merge =
    typeof config.merge_delimiters === 'boolean'
      ? config.merge_delimiters
      : (chosen ?? picked?.delimiters ?? []).includes(' ')
  const [record, setRecord] = useState<string | undefined>()
  const [busy, setBusy] = useState(false)
  const [allColumns, setAllColumns] = useState(false)
  const [matching, setMatching] = useState<string | null>(null)
  // Columns named here before any sample file shows them.
  const [named, setNamed] = useState<string[]>([])
  const [naming, setNaming] = useState('')
  const maps = (config.value_maps ?? {}) as Record<string, ValueMapSpec>
  // The values an enum field takes, if it takes only some.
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
  // The distinct values a column holds in the sample, with how many.
  const distinctOf = (col: string) => {
    const at = sample?.columns.findIndex((c) => c.heading === col) ?? -1
    const counts = new Map<string, number>()
    for (const r of at >= 0 ? (sample?.rows ?? []) : [])
      counts.set(r[at], (counts.get(r[at]) ?? 0) + 1)
    return [...counts]
  }
  const [error, setError] = useState<string | null>(null)
  const { data: rec } = useRecord(record)
  const mapping = mapOf(config.field_mapping)
  const key = strings(config.match_on)
  const optional = strings(config.optional_columns)
  const fields = schema ? fieldsWithInherited(schema, schemas, false) : []
  const names = fields.map((f) => f.name)
  const mapped = Object.keys(mapping).length > 0
  const columns = [
    ...new Set([
      ...(sample?.columns.map((c) => c.heading) ?? []),
      ...Object.keys(mapping),
      ...named,
    ]),
  ]
  // With no mapping, a column goes in the field of the same name.
  const fieldOf = (col: string) =>
    mapping[col] ?? (!mapped && names.includes(col) ? col : '')

  function commit(
    next: Record<string, string>,
    nextKey = key,
    nextOpt = optional,
  ) {
    const kept = Object.values(next)
    onChange({
      field_mapping: next,
      match_on: nextKey.filter((k) => kept.includes(k)),
      optional_columns: nextOpt.filter((c) => c in next),
    })
  }
  const all = () =>
    Object.fromEntries(columns.map((c) => [c, fieldOf(c)]).filter(([, f]) => f))

  // The preview follows the separators as they are chosen.
  async function read(
    f: FileRef,
    delimiters = chosen ?? undefined,
    mergeIt = typeof config.merge_delimiters === 'boolean' ? merge : undefined,
  ) {
    setBusy(true)
    setError(null)
    setRef(f)
    try {
      setSample(
        await importsApi.inspect(
          f.sha256,
          f.filename,
          null,
          delimiters,
          mergeIt,
        ),
      )
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  async function upload(files: File[]) {
    if (!files[0]) return
    setBusy(true)
    setError(null)
    try {
      const sent = await filesApi.uploadBatch([files[0]])
      if (sent.files.length === 0) throw new Error('The file was not received.')
      await read({ sha256: sent.files[0].sha256, filename: files[0].name })
    } catch (e) {
      setError(errorMessage(e))
      setBusy(false)
    }
  }
  const recordFiles = Object.entries(rec?.data ?? {}).flatMap(([k, v]) =>
    isFile(v) ? [{ field: k, ref: v }] : [],
  )

  return (
    <div className="space-y-3">
      <div className={`space-y-2 ${fromTry ? 'hidden' : ''}`}>
        <p className="text-sm text-fg-muted">
          {parts.fields
            ? 'Test the earlier steps to see the columns, or upload a sample'
            : 'Columns of the table'}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <div className="min-w-[14rem] flex-1">
            <FileDropZone
              compact
              accept=".csv,.tsv,.txt,.xlsx,.xlsm,.xls"
              inputLabel="Sample file"
              disabled={busy}
              onFiles={(f) => void upload(f)}
            >
              {busy ? 'Reading…' : 'Choose a sample file'}
            </FileDropZone>
          </div>
          {recordKind && (
            <div className="min-w-[14rem] flex-1">
              <RecordSearchPicker
                schemaName={recordKind}
                value={record}
                onChange={setRecord}
                aria-label="Sample file from a record"
                placeholder="or a file of a record"
              />
            </div>
          )}
        </div>
        {recordFiles.map((f) => (
          <Button
            key={f.field}
            size="sm"
            variant="ghost"
            onClick={() => void read(f.ref)}
          >
            Read {f.ref.filename}
          </Button>
        ))}
        {sample && sample.sheets.length > 1 && ref && (
          <Select
            size="sm"
            aria-label="Sheet"
            value={sample.sheet ?? ''}
            onChange={(e) =>
              void importsApi
                .inspect(ref.sha256, ref.filename, e.target.value)
                .then(setSample)
            }
          >
            {sample.sheets.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </Select>
        )}
        {error && <p className="text-xs text-danger">{error}</p>}
      </div>
      {parts.split && !(picked && picked.delimiters.length === 0) && (
        <div className="space-y-1">
          <p className="text-sm text-fg-muted">
            Separators
            {chosen === null
              ? `: found from the file${found ? ` (${found})` : ''}`
              : ''}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            {SEPARATORS.map((sep) => (
              <label
                key={sep.value}
                className="flex items-center gap-1 text-sm"
              >
                <Checkbox
                  checked={split.includes(sep.value)}
                  onChange={(e) => {
                    const next = e.target.checked
                      ? [...split, sep.value]
                      : split.filter((d) => d !== sep.value)
                    onChange({ delimiters: next.length ? next : undefined })
                    if (ref) void read(ref, next)
                  }}
                />
                {sep.label}
              </label>
            ))}
            <Input
              size="sm"
              aria-label="Another separator"
              placeholder="Other…"
              className="w-24"
              onChange={(e) => {
                const other = e.target.value
                const next = [
                  ...split.filter((d) => SEPARATORS.some((s) => s.value === d)),
                  ...(other ? [other] : []),
                ]
                onChange({ delimiters: next.length ? next : undefined })
                if (ref) void read(ref, next)
              }}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={merge}
              onChange={(e) => {
                onChange({ merge_delimiters: e.target.checked })
                if (ref) void read(ref, split, e.target.checked)
              }}
            />
            Repeated separators count as one
          </label>
        </div>
      )}
      {columns.length > 0 && !parts.fields && (
        <p className="font-mono text-xs">{columns.join(' · ')}</p>
      )}
      {columns.length > 0 && parts.fields && (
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
                      onChange={(e) => {
                        const next = all()
                        if (e.target.value) next[col] = e.target.value
                        else delete next[col]
                        commit(next)
                      }}
                    >
                      <option value="">Not saved</option>
                      {fields.map((f) => (
                        <option key={f.name} value={f.name}>
                          {f.label}
                        </option>
                      ))}
                    </Select>
                    {choicesOf(field) && (
                      <button
                        type="button"
                        className="block text-xs text-accent"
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
      )}
      {parts.fields && (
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
            onChange={(e) => setNaming(e.target.value)}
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
      )}
      {parts.fields && columns.length > 6 && (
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
