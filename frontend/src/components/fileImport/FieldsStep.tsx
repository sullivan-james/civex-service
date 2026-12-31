import { useState } from 'react'
import type { FileGroup, Layout, PathPart } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import {
  Button,
  Field,
  FormError,
  IconButton,
  Input,
  Select,
  Subheading,
} from '../ui'
import { ChevronDown, ChevronRight, X } from '../ui/icons'
import {
  ALL,
  fileFields,
  giveRecord,
  groupKey,
  kindsOf,
  likelyField,
  nameParts,
  notGiven,
  reading,
  readingFor,
  sendFiles,
  shown,
  toKey,
  unplaced,
  type FileGoes,
  type Goes,
  type Plan,
} from './plan'

const NEW = '__new__'
const MIXED = '__mixed__'
/** Folders shown at once under a type of file; more start folded away. */
const OPEN_AT_MOST = 8

const labelOf = (kind: string, schemas: Schema[]) =>
  displayLabel(kind, schemas.find((s) => s.name === kind)?.label ?? null)

/** Step 2: which field each type of file goes in, folder by folder where they
 * differ, and what the folders and names above them say. */
export function FieldsStep({
  plan,
  onPlan,
  collections,
  schemas,
  layout,
  onTexts,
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
  /** Files with one of these in their path are listed apart. */
  onTexts: (texts: string[]) => void
  problem: string | null
  error: string | null
  onBack: () => void
  onNext: () => void
}) {
  const kinds = kindsOf(plan, schemas)
  const live = schemas.filter((s) => !s.deleted_at)
  const types = [...new Set(layout.files.map((g) => g.extension))].map((e) =>
    layout.files.filter((g) => g.extension === e),
  )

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
          {types.map((groups) => (
            <TypeRows
              key={groups[0].extension}
              groups={groups}
              plan={plan}
              schemas={live}
              onSend={(some, goes) =>
                onPlan(sendFiles(plan, some, goes, layout, schemas))
              }
              onUnsplit={(text) =>
                onTexts(plan.texts.filter((t) => t !== text))
              }
            />
          ))}
        </Rows>
        <SplitBy
          onSplit={(text) => onTexts([...new Set([...plan.texts, text])])}
        />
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
                onGoes={(goes) =>
                  onPlan({ ...plan, levels: put(plan.levels, i, goes) })
                }
              />
            ))}
          </Rows>
        </section>
      )}

      {Object.entries(nameParts(plan, layout)).map(([kind, parts]) => {
        const missing = notGiven(plan, kind, schemas)
        if (!parts.length && !missing.length) return null
        return (
          <section key={kind} className="space-y-2">
            <Subheading>
              {labelOf(kind, schemas) || 'New kind'} names
            </Subheading>
            {parts.length > 0 && (
              <Rows>
                {parts.map((part) => (
                  <PartRow
                    key={part.name}
                    part={part}
                    goes={plan.names[kind]?.[part.name]}
                    kinds={[kind]}
                    schemas={schemas}
                    onGoes={(goes) =>
                      onPlan({
                        ...plan,
                        names: {
                          ...plan.names,
                          [kind]: put(plan.names[kind] ?? {}, part.name, goes),
                        },
                      })
                    }
                  />
                ))}
              </Rows>
            )}
            {missing.length > 0 && (
              <p className="text-sm text-attention">
                Nothing gives{' '}
                {missing.map((f) => displayLabel(f.name, f.label)).join(', ')}.
              </p>
            )}
          </section>
        )
      })}

      {plan.collection &&
        unplaced(plan, layout, schemas).map((kind) => (
          <div key={kind} className="max-w-md">
            <Field label={`${labelOf(kind, schemas)} they are all in`}>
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
  'grid min-h-12 items-center gap-3 px-3 py-2 sm:grid-cols-[minmax(0,1fr)_20rem]'

function put<K extends PropertyKey>(
  all: Record<K, Goes>,
  at: K,
  goes: Goes | undefined,
): Record<K, Goes> {
  const next = { ...all }
  if (goes) next[at] = goes
  else delete next[at]
  return next
}

/** A type of file, and under it the folders they are in: sent somewhere all
 * together, or folder by folder. */
function TypeRows({
  groups,
  plan,
  schemas,
  onSend,
  onUnsplit,
}: {
  groups: FileGroup[]
  plan: Plan
  schemas: Schema[]
  onSend: (groups: FileGroup[], goes: FileGoes | null) => void
  onUnsplit: (text: string) => void
}) {
  const [open, setOpen] = useState(groups.length <= OPEN_AT_MOST)
  const type = groups[0].extension || 'No extension'
  const split = groups.length > 1
  return (
    <div className="py-1">
      <div className={ROW}>
        <div className="flex min-w-0 items-center gap-1">
          {split && (
            <IconButton
              aria-label={`Folders with ${type} files`}
              aria-expanded={open}
              onClick={() => setOpen(!open)}
              icon={open ? ChevronDown : ChevronRight}
            />
          )}
          <span className="font-medium text-fg" title={groups[0].example}>
            {type}
          </span>
        </div>
        <Destination
          name={type}
          goes={groups.map((g) => plan.files[groupKey(g)])}
          plan={plan}
          extension={groups[0].extension}
          schemas={schemas}
          onGoes={(goes) => onSend(groups, goes)}
        />
      </div>
      {split &&
        open &&
        groups.map((g) => (
          <div key={groupKey(g)} className={ROW}>
            <div className="flex min-w-0 items-center gap-1 pl-9 text-sm">
              <span className="truncate text-fg-muted" title={g.example}>
                {g.text ? `“${g.text}”` : (g.folder ?? 'Other folders')}
                {g.folder === '' && 'Not in a folder'}
              </span>
              {g.text && (
                <IconButton
                  aria-label={`Don't list “${g.text}” apart`}
                  onClick={() => onUnsplit(g.text!)}
                  icon={X}
                />
              )}
            </div>
            <Destination
              name={`${type} in ${g.text ?? g.folder}`}
              goes={[plan.files[groupKey(g)]]}
              plan={plan}
              extension={g.extension}
              schemas={schemas}
              onGoes={(goes) => onSend([g], goes)}
            />
          </div>
        ))}
    </div>
  )
}

/** The one menu that says where files go: a file field of a kind of record. */
function Destination({
  name,
  goes,
  plan,
  extension,
  schemas,
  onGoes,
}: {
  name: string
  goes: (FileGoes | undefined)[]
  plan: Plan
  extension: string
  schemas: Schema[]
  onGoes: (goes: FileGoes | null) => void
}) {
  const [first] = goes
  const mixed = goes.some(
    (g) => g?.kind !== first?.kind || g?.field !== first?.field,
  )
  const isNew = !mixed && first?.kindLabel !== undefined
  // The kinds that take files come first, each with its likeliest field first.
  const taking = schemas.filter((s) => fileFields(s).length)
  const others = schemas.filter((s) => !fileFields(s).length)
  const value = mixed
    ? MIXED
    : isNew
      ? NEW
      : first
        ? `${first.kind}.${first.field}`
        : ''
  return (
    <div className="flex gap-2">
      <Select
        size="sm"
        className="w-full min-w-0"
        aria-label={`Where ${name} files go`}
        value={value}
        onChange={(e) => {
          const v = e.target.value
          if (v === NEW)
            return onGoes({
              kind: '',
              kindLabel: '',
              field: 'file',
              newField: true,
            })
          if (!v) return onGoes(null)
          const [kind, field] = v.split('.')
          const there = schemas
            .find((s) => s.name === kind)
            ?.fields.some((f) => f.name === field)
          onGoes({ kind, field, ...(there ? {} : { newField: true }) })
        }}
      >
        {mixed && (
          <option value={MIXED} disabled>
            Different places
          </option>
        )}
        <option value="">Leave out</option>
        {taking.map((s) => {
          const likely = likelyField(plan, s, extension)
          const fields = fileFields(s).sort(
            (a, b) => Number(b === likely) - Number(a === likely),
          )
          return (
            <optgroup key={s.name} label={displayLabel(s.name, s.label)}>
              {fields.map((f) => (
                <option key={f} value={`${s.name}.${f}`}>
                  {displayLabel(s.name, s.label)} ›{' '}
                  {displayLabel(
                    f,
                    s.fields.find((x) => x.name === f)?.label ?? null,
                  )}
                </option>
              ))}
            </optgroup>
          )
        })}
        <optgroup label="Makes a field “File”">
          {others.map((s) => (
            <option key={s.name} value={`${s.name}.file`}>
              {displayLabel(s.name, s.label)}
            </option>
          ))}
          <option value={NEW}>New kind…</option>
        </optgroup>
      </Select>
      {isNew && (
        <Input
          size="sm"
          className="w-full min-w-0"
          aria-label="Name of the new kind"
          placeholder="Name"
          value={first?.kindLabel ?? ''}
          onChange={(e) =>
            onGoes({
              kind: toKey(e.target.value),
              kindLabel: e.target.value,
              field: 'file',
              newField: true,
            })
          }
        />
      )}
    </div>
  )
}

/** Sets files apart that neither their type nor their folder does. */
function SplitBy({ onSplit }: { onSplit: (text: string) => void }) {
  const [text, setText] = useState('')
  return (
    <form
      className="flex max-w-lg items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (text.trim()) onSplit(text.trim())
        setText('')
      }}
    >
      <Input
        size="sm"
        className="w-full"
        aria-label="List files apart whose path contains"
        placeholder="Set files apart by a word in their name or folders"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <Button type="submit" size="sm" disabled={!text.trim()}>
        Split
      </Button>
    </form>
  )
}

/** A part of the paths, and the field it goes in. */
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
  const examples = reading(part, goes, schemas, folder)?.examples ?? []
  return (
    <div className={ROW}>
      <span className="min-w-0 truncate text-sm">
        {!folder && <span className="text-fg">{part.name}: </span>}
        <span className="text-fg-muted">
          {examples.slice(0, 3).map(shown).join(', ')}
          {examples.length > 3 && '…'}
        </span>
      </span>
      <div className="flex gap-2">
        <Select
          size="sm"
          className="w-full min-w-0"
          aria-label={`What ${part.name} is`}
          value={goes ? `${goes.kind}.${goes.create ? NEW : goes.field}` : ''}
          onChange={(e) => {
            const [kind, field] = e.target.value.split('.')
            if (field === undefined) onGoes(undefined)
            else if (field === NEW)
              onGoes({ kind, field: toKey(part.name), create: true })
            else onGoes({ kind, field })
          }}
        >
          <option value="">Ignore</option>
          {kinds.map((k) => (
            <optgroup key={k} label={labelOf(k, schemas)}>
              {(schemas.find((s) => s.name === k)?.fields ?? [])
                .filter((f) => readingFor(part, f.type))
                .map((f) => (
                  <option key={f.name} value={`${k}.${f.name}`}>
                    {folder && `${labelOf(k, schemas)} › `}
                    {displayLabel(f.name, f.label)}
                  </option>
                ))}
              <option value={`${k}.${NEW}`}>New field…</option>
            </optgroup>
          ))}
        </Select>
        {goes?.create && (
          <Input
            size="sm"
            className="w-full min-w-0"
            aria-label="Name of the new field"
            value={goes.field}
            onChange={(e) => onGoes({ ...goes, field: toKey(e.target.value) })}
          />
        )}
      </div>
    </div>
  )
}
