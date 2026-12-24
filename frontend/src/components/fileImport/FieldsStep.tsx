import type { FileShape, Layout, PathPart } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import { Button, Field, FormError, Input, Select, Subheading } from '../ui'
import {
  ALL,
  chooseKind,
  fileFields,
  giveRecord,
  kindsOf,
  reading,
  readingFor,
  shapeKey,
  shown,
  toKey,
  unplaced,
  type FileGoes,
  type Goes,
  type Plan,
} from './plan'

const NEW = '__new__'

/** Step 2: which kind and field each shape of file goes in, and what each
 * level of folder is. */
export function FieldsStep({
  plan,
  onPlan,
  collections,
  schemas,
  layout,
  problem,
  error,
  onBack,
  onNext,
}: {
  plan: Plan
  onPlan: (next: Plan) => void
  collections: string[]
  schemas: Schema[]
  layout: Layout
  problem: string | null
  error: string | null
  onBack: () => void
  onNext: () => void
}) {
  const kinds = kindsOf(plan, schemas)
  const label = (kind: string) =>
    displayLabel(kind, schemas.find((s) => s.name === kind)?.label ?? null)

  return (
    <div className="space-y-6">
      {(collections.length > 1 || !plan.collection) && (
        <div className="max-w-xs">
          <Field label="Collection">
            <Select
              value={plan.collection}
              onChange={(e) => onPlan({ ...plan, collection: e.target.value })}
            >
              <option value="">Choose…</option>
              {collections.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </Field>
        </div>
      )}

      <section className="space-y-2">
        <Subheading>Files</Subheading>
        <Rows>
          {layout.files.map((shape) => (
            <FileRow
              key={shapeKey(shape)}
              shape={shape}
              goes={plan.files[shapeKey(shape)]}
              schemas={schemas}
              onKind={(kind) =>
                onPlan(chooseKind(plan, shape, kind, layout, schemas))
              }
              onGoes={(goes) =>
                onPlan({
                  ...plan,
                  files: { ...plan.files, [shapeKey(shape)]: goes },
                })
              }
            />
          ))}
        </Rows>
      </section>

      {kinds.length > 0 && layout.folders.length > 0 && (
        <section className="space-y-2">
          <Subheading>Folders</Subheading>
          <Rows>
            {layout.folders.map((part, i) => (
              <PartRow
                key={part.name}
                part={part}
                folder
                goes={plan.levels[i]}
                kinds={kinds}
                schemas={schemas}
                onGoes={(goes) => {
                  const { [i]: _, ...levels } = plan.levels
                  onPlan({
                    ...plan,
                    levels: goes ? { ...levels, [i]: goes } : levels,
                  })
                }}
              />
            ))}
          </Rows>
        </section>
      )}

      {plan.collection &&
        unplaced(plan, layout, schemas).map((kind) => (
          <div key={kind} className="max-w-md">
            <Field label={`${label(kind)} they are all in`}>
              <RecordSearchPicker
                schemaName={kind}
                collection={plan.collection}
                placeholder="Search…"
                value={plan.given[kind]?.[ALL]?.id}
                onChange={(id) =>
                  onPlan({
                    ...plan,
                    given: giveRecord(plan.given, kind, ALL, id),
                  })
                }
              />
            </Field>
          </div>
        ))}

      <FormError message={error} />
      <div className="flex items-center gap-2">
        <Button onClick={onBack}>Back</Button>
        <Button variant="primary" disabled={!!problem} onClick={onNext}>
          Next: check
        </Button>
        {problem && <span className="text-sm text-fg-muted">{problem}</span>}
      </div>
    </div>
  )
}

function Rows({ children }: { children: React.ReactNode }) {
  return (
    <div className="divide-y divide-border rounded-md border border-border">
      {children}
    </div>
  )
}

const ROW =
  'grid items-center gap-3 px-3 py-2 sm:grid-cols-[minmax(0,1fr)_11rem_13rem]'

function FileRow({
  shape,
  goes,
  schemas,
  onKind,
  onGoes,
}: {
  shape: FileShape
  goes: FileGoes | undefined
  schemas: Schema[]
  onKind: (kind: string) => void
  onGoes: (goes: FileGoes) => void
}) {
  const live = schemas.filter((s) => !s.deleted_at)
  const schema = schemas.find((s) => s.name === goes?.kind)
  const fields = fileFields(schema)
  const isNew = goes ? goes.kindLabel !== null : false
  return (
    <div>
      <div className={ROW}>
        <div className="min-w-0 text-sm" title={shape.example}>
          <span className="block truncate font-mono text-fg">
            {shape.example.split('/').pop()}
          </span>
          <span className="block truncate text-xs text-fg-muted">
            {shape.example.split('/').slice(0, -1).join(' / ')}
          </span>
        </div>
        <Select
          size="sm"
          aria-label={`What ${shape.shape} is`}
          value={isNew ? NEW : (goes?.kind ?? '')}
          onChange={(e) =>
            e.target.value === NEW
              ? onGoes({
                  kind: '',
                  kindLabel: '',
                  field: 'file',
                  newField: true,
                  parts: {},
                })
              : onKind(e.target.value)
          }
        >
          <option value="">Leave out</option>
          {live.map((s) => (
            <option key={s.name} value={s.name}>
              {displayLabel(s.name, s.label)}
            </option>
          ))}
          <option value={NEW}>New kind…</option>
        </Select>
        {goes && isNew ? (
          <Input
            size="sm"
            aria-label="Name of the new kind"
            placeholder="Name"
            value={goes.kindLabel ?? ''}
            onChange={(e) =>
              onGoes({
                ...goes,
                kindLabel: e.target.value,
                kind: toKey(e.target.value),
                parts: Object.fromEntries(
                  Object.entries(goes.parts).map(([i, g]) => [
                    i,
                    { ...g, kind: toKey(e.target.value) },
                  ]),
                ),
              })
            }
          />
        ) : goes ? (
          <Select
            size="sm"
            aria-label="File field"
            value={goes.newField ? NEW : goes.field}
            onChange={(e) =>
              onGoes({
                ...goes,
                field: e.target.value === NEW ? 'file' : e.target.value,
                newField: e.target.value === NEW,
              })
            }
          >
            {fields.map((f) => (
              <option key={f} value={f}>
                {displayLabel(
                  f,
                  schema?.fields.find((x) => x.name === f)?.label ?? null,
                )}
              </option>
            ))}
            {!fields.includes('file') && (
              <option value={NEW}>New field “File”</option>
            )}
          </Select>
        ) : null}
      </div>
      {goes?.kind &&
        shape.parts.map((part, i) => (
          <PartRow
            key={i}
            part={part}
            goes={goes.parts[i]}
            kinds={[goes.kind]}
            schemas={schemas}
            onGoes={(g) => {
              const { [i]: _, ...parts } = goes.parts
              onGoes({ ...goes, parts: g ? { ...parts, [i]: g } : parts })
            }}
          />
        ))}
    </div>
  )
}

/** A part of the paths, and the field it goes in: of the one kind there is,
 * or of a kind chosen first. */
function PartRow({
  part,
  goes,
  kinds,
  schemas,
  folder = false,
  onGoes,
}: {
  part: PathPart
  goes: Goes | undefined
  kinds: string[]
  schemas: Schema[]
  folder?: boolean
  onGoes: (goes: Goes | undefined) => void
}) {
  const kind = goes?.kind ?? (folder ? '' : kinds[0])
  const schema = schemas.find((s) => s.name === kind)
  const takes = (schema?.fields ?? []).filter((f) => readingFor(part, f.type))
  const examples = reading(part, goes, schemas, folder).examples
  return (
    <div className={`${ROW} ${folder ? '' : 'pt-0'}`}>
      <span
        className={`min-w-0 truncate text-sm text-fg-muted ${folder ? '' : 'pl-6'}`}
      >
        {examples.slice(0, 3).map(shown).join(', ')}
        {examples.length > 3 && '…'}
      </span>
      {folder ? (
        <Select
          size="sm"
          aria-label={`What ${part.name} is`}
          value={kind}
          onChange={(e) => {
            const s = schemas.find((x) => x.name === e.target.value)
            const f = s?.fields.find((x) => readingFor(part, x.type))
            onGoes(
              e.target.value
                ? {
                    kind: e.target.value,
                    field: f?.name ?? toKey(part.name),
                    create: !f,
                  }
                : undefined,
            )
          }}
        >
          <option value="">Ignore</option>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {displayLabel(
                k,
                schemas.find((s) => s.name === k)?.label ?? null,
              )}
            </option>
          ))}
        </Select>
      ) : (
        <span />
      )}
      {(!folder || goes) && (
        <div className="flex gap-2">
          <Select
            size="sm"
            className="w-full min-w-0"
            aria-label={`Field for ${part.name}`}
            value={goes ? (goes.create ? NEW : goes.field) : ''}
            onChange={(e) => {
              const v = e.target.value
              onGoes(
                v === NEW
                  ? { kind, field: toKey(part.name), create: true }
                  : v
                    ? { kind, field: v }
                    : undefined,
              )
            }}
          >
            {!folder && <option value="">Ignore</option>}
            {takes.map((f) => (
              <option key={f.name} value={f.name}>
                {displayLabel(f.name, f.label)}
              </option>
            ))}
            <option value={NEW}>New field…</option>
          </Select>
          {goes?.create && (
            <Input
              size="sm"
              className="w-full min-w-0"
              aria-label="Name of the new field"
              value={goes.field}
              onChange={(e) =>
                onGoes({ ...goes, field: toKey(e.target.value) })
              }
            />
          )}
        </div>
      )}
    </div>
  )
}
