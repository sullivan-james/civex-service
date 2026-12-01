import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { useDebouncedValue } from '../../../hooks/useDebouncedValue'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Button,
  Checkbox,
  CheckRow,
  Disclosure,
  Field,
  Input,
  Modal,
  ModalBody,
  ModalHeader,
  Select,
  SegmentedControl,
  Textarea,
} from '../../ui'
import { PatternFromExampleDialog } from '../../files/PatternFromExample'
import { FolderBrowser } from '../../settings/FolderBrowser'
import { useHasFeature } from '../../../hooks/useFeatures'
import { useExampleFilenames } from '../../../hooks/useExampleFilenames'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import type { Setting, SettingHint } from '../../../utils/pluginSettings'

/** What a setting's control needs to know beyond its own value: the step's
 * other settings (a field list depends on the schema chosen beside it) and
 * the schema the workflow runs on. */
export interface SettingContext {
  schema: string
  config: Record<string, unknown>
  settings: Setting[]
  schemas: Schema[]
  collections: Collection[]
  /** Whether the workflow asks for files when it is run. */
  takesFiles: boolean
}

interface Props {
  setting: Setting
  value: unknown
  onChange: (value: unknown) => void
  ctx: SettingContext
  /** Set several settings of the step at once (a pattern built from an
   * example also fills its date format). */
  onChangeSome: (values: Record<string, unknown>) => void
  missing?: boolean
}

function str(v: unknown): string {
  return v === undefined || v === null ? '' : String(v)
}

/** The schema a `field` setting lists the fields of: the one in the setting
 * it names (`of`), else the workflow's. */
function schemaFor(hint: SettingHint, ctx: SettingContext): string {
  return hint.of ? str(ctx.config[hint.of]) : ctx.schema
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

/** Fields of the record and what to put in each (`field_values`): a field
 * chosen from the kind, then a value, or another field to copy. */
function FieldValuesControl({
  value,
  onChange,
  ctx,
  id,
}: Props & { id?: string }) {
  const schema = ctx.schemas.find((s) => s.name === ctx.schema)
  const rows = Object.entries((value as Record<string, unknown> | null) ?? {})
  if (!schema)
    return (
      <NoKindYet id={id} of={false} value={rows.map(([k]) => k).join(', ')} />
    )
  const fields = fieldsWithInherited(schema, ctx.schemas, false)
  const labelOf = (name: string) =>
    fields.find((f) => f.name === name)?.label ??
    `${name} (not a field of ${ctx.schema})`
  const set = (next: [string, unknown][]) =>
    onChange(next.length ? Object.fromEntries(next) : {})
  const free = fields.filter((f) => !rows.some(([k]) => k === f.name))
  return (
    <div className="space-y-2" id={id}>
      {rows.map(([key, v], i) => {
        const copies = fromField(v)
        return (
          <div key={key} className="flex flex-wrap items-center gap-2">
            <Select
              size="sm"
              aria-label="Field"
              value={key}
              onChange={(e) =>
                set(rows.map((r, j) => (j === i ? [e.target.value, r[1]] : r)))
              }
            >
              <option value={key}>{labelOf(key)}</option>
              {free.map((f) => (
                <option key={f.name} value={f.name}>
                  {f.label}
                </option>
              ))}
            </Select>
            <Select
              size="sm"
              aria-label={`How ${labelOf(key)} is set`}
              value={copies !== null ? 'copy' : 'value'}
              onChange={(e) =>
                set(
                  rows.map((r, j) =>
                    j === i
                      ? [
                          r[0],
                          e.target.value === 'copy' ? { from_field: '' } : '',
                        ]
                      : r,
                  ),
                )
              }
            >
              <option value="value">to</option>
              <option value="copy">copied from</option>
            </Select>
            {copies !== null ? (
              <Select
                size="sm"
                aria-label={`${labelOf(key)} copied from`}
                value={copies}
                onChange={(e) =>
                  set(
                    rows.map((r, j) =>
                      j === i ? [r[0], { from_field: e.target.value }] : r,
                    ),
                  )
                }
              >
                <option value="">— choose a field —</option>
                {fields
                  .filter((f) => f.name !== key)
                  .map((f) => (
                    <option key={f.name} value={f.name}>
                      {f.label}
                    </option>
                  ))}
              </Select>
            ) : (
              <Input
                size="sm"
                aria-label={`${labelOf(key)} value`}
                value={str(v)}
                onChange={(e) =>
                  set(
                    rows.map((r, j) => (j === i ? [r[0], e.target.value] : r)),
                  )
                }
              />
            )}
            <Button
              size="sm"
              variant="ghost"
              aria-label={`Don’t set ${labelOf(key)}`}
              onClick={() => set(rows.filter((_, j) => j !== i))}
            >
              Remove
            </Button>
          </div>
        )
      })}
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

/** The file field the names a pattern reads come from: for a pattern on the
 * names in a field (`on: field`), that field of the workflow's record; for
 * files given at a run (`on: files`), the step's file field, whose existing
 * files are usually named the same way. */
function exampleSource(
  setting: Setting,
  ctx: SettingContext,
): { schema: string; field: string } {
  const on = setting.hint.on
  if (on && on !== 'files')
    return { schema: ctx.schema, field: str(ctx.config[on]) }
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
  const source = exampleSource(setting, ctx)
  const examples = useExampleFilenames(source.schema, source.field)
  const matchOn = Array.isArray(ctx.config.match_on)
    ? str(ctx.config.match_on[0])
    : ''
  const preview = useFilePreview(
    examples,
    str(ctx.config.schema),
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
      <Disclosure summary="Advanced: the pattern">
        <div className="p-3">
          <Input
            size="sm"
            value={str(value)}
            aria-label="Pattern"
            className="font-mono"
            placeholder="sel_(\\d+)"
            onChange={(e) => onChange(e.target.value)}
          />
        </div>
      </Disclosure>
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

/** A folder on the computer civex runs on: typed, or chosen from a list of
 * its folders (a browser can't see them itself). */
function FolderControl({ value, onChange, id }: Props & { id?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Input
        size="sm"
        id={id}
        value={str(value)}
        className="min-w-0 flex-1 font-mono"
        placeholder="/path/to/the/folder"
        onChange={(e) => onChange(e.target.value)}
      />
      <Button size="sm" onClick={() => setOpen(true)}>
        Choose a folder…
      </Button>
      {open && (
        <Modal onClose={() => setOpen(false)}>
          <ModalHeader>Choose a folder</ModalHeader>
          <ModalBody>
            <FolderBrowser
              initialPath={str(value)}
              onSelect={(path) => {
                onChange(path)
                setOpen(false)
              }}
              onCancel={() => setOpen(false)}
            />
          </ModalBody>
        </Modal>
      )}
    </div>
  )
}

function Control(props: Props & { id?: string }) {
  const { setting, value, onChange, ctx, id } = props
  const { hint } = setting
  const has = useHasFeature()
  switch (hint.kind) {
    case 'folder':
      return <FolderControl {...props} />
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
          <option value="">— choose a kind of record —</option>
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
    case 'choice': {
      const current = str(value === undefined ? setting.default : value)
      const options = (hint.choices ?? []).filter(
        (o) => !o.feature || has(o.feature),
      )
      return (
        <Select
          size="sm"
          id={id}
          value={current}
          onChange={(e) => onChange(e.target.value)}
        >
          {!setting.required && setting.default === undefined && (
            <option value="">—</option>
          )}
          {current && !options.some((o) => o.value === current) && (
            <option value={current}>{current}</option>
          )}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      )
    }
    case 'pattern':
      return <PatternControl {...props} />
  }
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
    case 'object':
      return <ObjectControl {...props} />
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

/** A mapping setting as `key: value` lines; kept as typed until it reads. */
function ObjectControl({ value, onChange, id }: Props & { id?: string }) {
  const initial = Object.entries(
    (value as Record<string, unknown> | null) ?? {},
  )
    .map(([k, v]) => `${k}: ${str(v)}`)
    .join('\n')
  const [draft, setDraft] = useState(initial)
  return (
    <Textarea
      id={id}
      rows={3}
      value={draft}
      className="font-mono text-xs"
      placeholder="column: field"
      onChange={(e) => {
        setDraft(e.target.value)
        const out: Record<string, string> = {}
        for (const line of e.target.value.split('\n')) {
          const at = line.indexOf(':')
          if (at > 0) out[line.slice(0, at).trim()] = line.slice(at + 1).trim()
        }
        onChange(Object.keys(out).length ? out : null)
      }}
    />
  )
}

/** Whether a setting's value is "from this record's field X": any setting
 * of any step may be (`{from_field: x}`). */
function fromField(value: unknown): string | null {
  if (
    value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    'from_field' in value
  )
    return str((value as { from_field: unknown }).from_field)
  return null
}

/** The settings that are plain text, numbers or a choice may take their
 * value from a field of the record the workflow runs on instead. */
function canTakeFromField(setting: Setting): boolean {
  const kind = setting.hint.kind
  if (kind) return false // (a choice, a field list, a pattern: not a typed value)
  return ['string', 'integer', 'number', 'boolean', 'any'].includes(
    setting.type,
  )
}

export function SettingControl(props: Props) {
  const { setting, missing, value, onChange, ctx } = props
  const field = fromField(value)
  const takeable = canTakeFromField(setting)
  return (
    <>
      <Field
        label={setting.title}
        info={setting.description || undefined}
        required={setting.required}
        error={missing ? 'Choose this to finish the step.' : undefined}
      >
        {field !== null ? (
          <FieldPicker
            {...props}
            setting={{ ...setting, hint: { kind: 'field' } }}
            value={field}
            onChange={(name) => onChange({ from_field: name })}
            ctx={ctx}
          />
        ) : (
          <Control {...props} />
        )}
      </Field>
      {takeable && (
        <button
          type="button"
          className="-mt-1 self-start text-xs text-accent opacity-60 hover:opacity-100 focus:opacity-100"
          onClick={() =>
            onChange(field === null ? { from_field: '' } : undefined)
          }
        >
          {field === null ? 'Use a field of the record' : 'Use a fixed value'}
        </button>
      )}
    </>
  )
}
