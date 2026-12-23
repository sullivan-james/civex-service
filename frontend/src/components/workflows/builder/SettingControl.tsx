import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { useDebouncedValue } from '../../../hooks/useDebouncedValue'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import { Button, Checkbox, CheckRow, Field, Input, Select } from '../../ui'
import { PatternFromExampleDialog } from '../../files/PatternFromExample'
import { useExampleFilenames } from '../../../hooks/useExampleFilenames'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import {
  titleOf,
  type Setting,
  type SettingHint,
} from '../../../utils/pluginSettings'
import { WhereFilter } from '../editor/WhereFilter'
import type { FilterTreeWire } from '../../../utils/filterTree'

/** What a setting's control needs to know beyond its own value: the step's
 * other settings (a field list depends on the schema chosen beside it) and
 * the schema the workflow runs on. */
export interface SettingContext {
  schema: string
  config: Record<string, unknown>
  settings: Setting[]
  schemas: Schema[]
  collections: Collection[]
}

interface Props {
  setting: Setting
  value: unknown
  onChange: (value: unknown) => void
  ctx: SettingContext & {
    config: Record<string, unknown>
    settings: Setting[]
  }
  /** Set several settings of the step at once (a pattern built from an
   * example also fills its date format). */
  onChangeSome: (values: Record<string, unknown>) => void
  missing?: boolean
}

function str(v: unknown): string {
  return v === undefined || v === null ? '' : String(v)
}

/** The kind of record a setting is about: the one in the setting it names
 * (`of`), else the workflow's. */
function schemaFor(hint: SettingHint, ctx: SettingContext): string {
  return (hint.of && str(ctx.config[hint.of])) || ctx.schema
}

/** A field picker before there is a kind of record to list the fields of:
 * no free text, just what to do first (and what is set already). */
function NoKindYet({
  id,
  of,
  value,
}: {
  id?: string
  of: boolean
  value: unknown
}) {
  const current = str(value)
  return (
    <Select size="sm" id={id} value={current} disabled onChange={() => {}}>
      <option value={current}>
        {current ||
          (of
            ? 'Choose the kind of record first'
            : 'Choose what the workflow runs on first')}
      </option>
    </Select>
  )
}

/** Fields of the kind of record and the value to put in each
 * (`field_values`). */
function FieldValuesControl({
  setting,
  value,
  onChange,
  ctx,
  id,
}: Props & { id?: string }) {
  const name = schemaFor(setting.hint, ctx)
  const schema = ctx.schemas.find((s) => s.name === name)
  const rows = Object.entries((value as Record<string, unknown> | null) ?? {})
  if (!schema)
    return (
      <NoKindYet id={id} of={false} value={rows.map(([k]) => k).join(', ')} />
    )
  const fields = fieldsWithInherited(schema, ctx.schemas, false)
  const labelOf = (field: string) =>
    fields.find((f) => f.name === field)?.label ??
    `${field} (not a field of ${name})`
  const set = (next: [string, unknown][]) => onChange(Object.fromEntries(next))
  const free = fields.filter((f) => !rows.some(([k]) => k === f.name))
  return (
    <div className="space-y-2" id={id}>
      {rows.map(([key, v]) => (
        <div key={key} className="flex flex-wrap items-center gap-2 text-sm">
          <span>{labelOf(key)}</span>
          <Input
            size="sm"
            className="w-48"
            aria-label={`${labelOf(key)} value`}
            value={str(v)}
            onChange={(e) =>
              set(rows.map((r) => (r[0] === key ? [key, e.target.value] : r)))
            }
          />
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Don’t set ${labelOf(key)}`}
            onClick={() => set(rows.filter(([k]) => k !== key))}
          >
            Remove
          </Button>
        </div>
      ))}
      {free.length > 0 && (
        <Select
          size="sm"
          aria-label="Add a field to set"
          value=""
          onChange={(e) =>
            e.target.value && set([...rows, [e.target.value, '']])
          }
        >
          <option value="">+ Add a field</option>
          {free.map((f) => (
            <option key={f.name} value={f.name}>
              {f.label}
            </option>
          ))}
        </Select>
      )}
    </div>
  )
}

/** Only some records: the filter the explorer and triggers use. */
function FilterControl({ setting, value, onChange, ctx }: Props) {
  const name = schemaFor(setting.hint, ctx)
  const schema = ctx.schemas.find((s) => s.name === name)
  if (!schema) return <NoKindYet of={!!setting.hint.of} value={null} />
  return (
    <WhereFilter
      key={name}
      schema={schema}
      schemas={ctx.schemas}
      value={(value as FilterTreeWire | undefined) ?? null}
      onChange={onChange}
    />
  )
}

function FieldPicker({
  setting,
  value,
  onChange,
  ctx,
  id,
}: Props & { id?: string }) {
  const name = schemaFor(setting.hint, ctx)
  const schema = ctx.schemas.find((s) => s.name === name)
  if (!schema) return <NoKindYet id={id} of={!!setting.hint.of} value={value} />
  const dtypes = setting.hint.dtypes
  const fields = fieldsWithInherited(schema, ctx.schemas, false).filter(
    (f) => !dtypes || dtypes.includes(f.dtype ?? ''),
  )
  const current = str(value)
  return (
    <Select
      size="sm"
      id={id}
      value={current}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">— choose a field —</option>
      {current && !fields.some((f) => f.name === current) && (
        <option value={current}>
          {current} (not a field of {name})
        </option>
      )}
      {fields.map((f) => (
        <option key={f.name} value={f.name}>
          {f.label}
          {f.source ? ` (from ${f.source})` : ''}
        </option>
      ))}
    </Select>
  )
}

/** Several fields of one kind (a `field` setting that is a list, with
 * `many`): a box per field the kind has of its own, kept in the order ticked. */
function FieldsPicker({ setting, value, onChange, ctx }: Props) {
  const name = schemaFor(setting.hint, ctx)
  const schema = ctx.schemas.find((s) => s.name === name)
  const chosen = Array.isArray(value) ? value.map(String) : []
  if (!schema)
    return <NoKindYet of={!!setting.hint.of} value={chosen.join(', ')} />
  const dtypes = setting.hint.dtypes
  const fields = fieldsWithInherited(schema, ctx.schemas, false).filter(
    (f) => !f.source && (!dtypes || dtypes.includes(f.dtype ?? '')),
  )
  const unknown = chosen.filter((c) => !fields.some((f) => f.name === c))
  return (
    <div className="max-h-48 space-y-1 overflow-y-auto">
      {[
        ...unknown.map((c) => ({
          name: c,
          label: `${c} (not a field of ${name})`,
        })),
        ...fields,
      ].map((f) => (
        <CheckRow
          key={f.name}
          compact
          title={f.label}
          checked={chosen.includes(f.name)}
          onChange={(on) =>
            onChange(
              on ? [...chosen, f.name] : chosen.filter((c) => c !== f.name),
            )
          }
        />
      ))}
    </div>
  )
}

/** The file field whose files show what names the pattern will meet: the
 * step's own file field. */
function exampleSource(ctx: SettingContext): { schema: string; field: string } {
  const fileSetting = ctx.settings.find(
    (s) =>
      s.hint.kind === 'field' &&
      (s.hint.dtypes ?? []).some((d) => d === 'file' || d === 'file_list'),
  )
  if (!fileSetting) return { schema: '', field: '' }
  return {
    schema: schemaFor(fileSetting.hint, ctx),
    field: str(ctx.config[fileSetting.key]),
  }
}

/** The record each of a few example file names would be attached to by the
 * step's own matching (the server, when the step says which field to match). */
function useFilePreview(
  names: string[],
  schema: string,
  matchOn: string,
  pattern: string,
  workflowSchema: string,
) {
  const asked = useDebouncedValue({ names: names.slice(0, 5), pattern }, 400)
  return useQuery({
    queryKey: ['file-preview', schema, matchOn, workflowSchema, asked],
    queryFn: () =>
      workflowsApi.previewFiles({
        names: asked.names,
        schema,
        match_on: matchOn,
        pattern: asked.pattern,
        workflow_schema: workflowSchema,
      }),
    enabled: !!(schema && matchOn && asked.pattern && asked.names.length),
    retry: false,
  })
}

function PatternControl(props: Props & { id?: string }) {
  const { setting, value, onChange, ctx, onChangeSome, id } = props
  const [open, setOpen] = useState(false)
  const source = exampleSource(ctx)
  const examples = useExampleFilenames(source.schema, source.field)
  const matchOn = Array.isArray(ctx.config.match_on)
    ? str(ctx.config.match_on[0])
    : ''
  const preview = useFilePreview(
    examples,
    str(ctx.config.schema) || ctx.schema,
    matchOn,
    str(value),
    ctx.schema,
  )
  const readAs = setting.hint.read_as
    ? str(ctx.config[setting.hint.read_as]) || 'string'
    : 'string'
  const dateKey = setting.hint.date_format
  const isDate = readAs === 'date' || readAs === 'datetime'
  // For a date the dialog starts from the date format, which is what it tries
  // on the names; the pattern is made from it.
  const initial = isDate && dateKey ? str(ctx.config[dateKey]) : str(value)
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" id={id} onClick={() => setOpen(true)}>
          Pick from an example file name…
        </Button>
      </div>
      {preview.data && (
        <ul className="space-y-0.5 text-xs text-fg-muted" aria-label="Examples">
          {preview.data.map((r) => (
            <li key={r.name}>
              <span className="font-mono">{r.name}</span> →{' '}
              {r.key === null
                ? 'no match'
                : r.record_id
                  ? (r.record_name ?? r.key)
                  : 'new record'}
            </li>
          ))}
        </ul>
      )}
      <label className="flex flex-col gap-1 text-xs text-fg-muted">
        Pattern
        <Input
          size="sm"
          value={str(value)}
          className="font-mono"
          placeholder="sel_(\\d+)"
          onChange={(e) => onChange(e.target.value)}
        />
      </label>
      {open && (
        <PatternFromExampleDialog
          kind={readAs}
          examples={examples}
          dateStyle="separate"
          checkClashes={!!setting.hint.keys}
          initialPattern={initial}
          onApply={(choice) => {
            onChangeSome({
              [setting.key]: choice.pattern,
              ...(dateKey ? { [dateKey]: choice.dateFormat ?? null } : {}),
            })
            setOpen(false)
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  )
}

function Control(props: Props & { id?: string }) {
  const { setting, value, onChange, ctx, id } = props
  const { hint } = setting
  switch (hint.kind) {
    case 'filter':
      return <FilterControl {...props} />
    case 'field_values':
      return <FieldValuesControl {...props} />
    case 'field':
      return setting.type === 'array' ? (
        <FieldsPicker {...props} />
      ) : (
        <FieldPicker {...props} />
      )
    case 'schema':
      return (
        <Select
          size="sm"
          id={id}
          value={str(value)}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">
            {setting.required
              ? '— choose a kind of record —'
              : 'What the workflow runs on'}
          </option>
          {ctx.schemas.map((s) => (
            <option key={s.id} value={s.name}>
              {displayLabel(s.name, s.label)}
            </option>
          ))}
        </Select>
      )
    case 'collection':
      return (
        <Select
          size="sm"
          id={id}
          value={str(value)}
          onChange={(e) => onChange(e.target.value)}
        >
          <option value="">The record’s own collection</option>
          {ctx.collections.map((c) => (
            <option key={c.id} value={c.name}>
              {c.name}
            </option>
          ))}
        </Select>
      )
    case 'record':
      return (
        <Input
          size="sm"
          id={id}
          value={str(value)}
          className="font-mono"
          placeholder="The record it runs on"
          onChange={(e) => onChange(e.target.value)}
        />
      )
    case 'pattern':
      return <PatternControl {...props} />
  }
  if (setting.choices)
    return (
      <Select
        size="sm"
        id={id}
        value={str(value ?? setting.default)}
        onChange={(e) => onChange(e.target.value)}
      >
        {!setting.required && setting.default === undefined && (
          <option value="">—</option>
        )}
        {setting.choices.map((c) => (
          <option key={c} value={c}>
            {titleOf(c)}
          </option>
        ))}
      </Select>
    )
  switch (setting.type) {
    case 'boolean':
      return (
        <Checkbox
          id={id}
          checked={value === undefined ? !!setting.default : !!value}
          onChange={(e) => onChange(e.target.checked)}
        />
      )
    case 'integer':
    case 'number':
      return (
        <Input
          size="sm"
          id={id}
          type="number"
          value={str(value)}
          placeholder={str(setting.default)}
          onChange={(e) =>
            onChange(e.target.value === '' ? null : Number(e.target.value))
          }
        />
      )
    case 'array':
      return (
        <Input
          size="sm"
          id={id}
          value={Array.isArray(value) ? value.join(', ') : str(value)}
          placeholder="One, another, …"
          onChange={(e) =>
            onChange(
              e.target.value
                .split(',')
                .map((v) => v.trim())
                .filter(Boolean),
            )
          }
        />
      )
  }
  return (
    <Input
      size="sm"
      id={id}
      value={str(value)}
      placeholder={setting.default ? str(setting.default) : undefined}
      className={hint.kind === 'date_format' ? 'font-mono' : undefined}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

export function SettingControl(props: Props) {
  const { setting, missing } = props
  return (
    <Field
      label={setting.title}
      info={setting.description || undefined}
      required={setting.required}
      error={missing ? 'Choose this to finish the step.' : undefined}
    >
      <Control {...props} />
    </Field>
  )
}
