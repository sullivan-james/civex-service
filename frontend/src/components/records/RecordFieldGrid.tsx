import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useUploadCollection } from '../../hooks/uploadCollection'
import { useFileUploads, type FileSender } from '../../hooks/useFileUploads'
import { usePermissions } from '../../hooks/useMe'
import type { Field } from '../../api/schemas'
import type { FileSaver } from '../../api/records'
import { ApiError } from '../../api/client'
import { fieldSaveErrors } from './saveErrors'
import { isPendingFile, pendingFile, type PendingFile } from './pendingFiles'
import { formatBytes, toInputProps } from '../../utils/restrictions'
import { formatSize } from '../../utils/storage'
import { formatDate, formatInstantDate } from '../../utils/dates'
import { displayLabel } from '../../utils/naming'
import { isGeometry, parseLocation, type Geometry } from '../../utils/geo'
import { LocatorMap } from '../ui/LocatorMap'
import { tidy, toFieldUnit } from '../../utils/units'
import {
  Checkbox,
  ConfirmDialog,
  FileDropZone,
  FormError,
  IconButton,
  Tooltip,
  Problem,
} from '../ui'
import { Paperclip, X } from '../ui/icons'
import { DynamicField, type FileRef } from './DynamicField'
import { acceptProblem, sizeProblem } from '../../utils/fileChecks'
import { ReferenceChips } from './ReferenceChips'
import type { FieldSaveError } from './saveErrors'
import { FieldValue } from './FieldValue'
import { FileLink, FileLocationChip } from './FileLocation'
import { fileListOf } from '../../utils/recordValues'

const isEmpty = (v: unknown) =>
  v === null ||
  v === undefined ||
  v === '' ||
  (Array.isArray(v) && v.length === 0)

const COMMIT_ON_ENTER = new Set([
  'string',
  'integer',
  'float',
  'date',
  'datetime',
  'url',
  'tags',
  'geo',
])

function sameValue(a: unknown, b: unknown) {
  return (isEmpty(a) && isEmpty(b)) || JSON.stringify(a) === JSON.stringify(b)
}

/** The draft as the API wants it; `undefined` clears the field, `null`
 * means the draft is unusable and the edit should be dropped. The one
 * conversion from an input's draft to a stored value (also a bulk edit's). */
export function toSaved(
  field: Field,
  draft: unknown,
): unknown | undefined | null {
  if (isEmpty(draft)) return undefined
  if (field.type === 'integer') {
    // Read whole: "1e5" is 100000, and "12.7" is refused, never cut to 12.
    const n = typeof draft === 'string' ? Number(draft.trim()) : Number(draft)
    return Number.isInteger(n) ? n : null
  }
  if (field.type === 'float') {
    const unit = field.restrictions?.unit
    if (typeof unit === 'string' && unit) {
      // "1024 ft" into a metres field: convert, never drop the unit.
      const r = toFieldUnit(String(draft), unit)
      if ('error' in r || !Number.isFinite(r.value)) return null
      return parseFloat(tidy(r.value))
    }
    const n = parseFloat(draft as string)
    // Not Infinity either: it would be sent as null, which clears the field.
    return Number.isFinite(n) ? n : null
  }
  if (field.type === 'geo' && typeof draft === 'string')
    return parseLocation(draft)
  return draft
}

/** Why a draft `toSaved` could not use was not saved, said under the field. */
function refusedDraft(field: Field, draft: unknown): string {
  if (field.type === 'integer') return 'A whole number is needed. Not saved.'
  if (field.type === 'float') {
    const unit = field.restrictions?.unit
    if (typeof unit === 'string' && unit && typeof draft === 'string') {
      const r = toFieldUnit(draft, unit)
      if ('error' in r) return `${r.error}. Not saved.`
    }
    return "Couldn't read that as a number. Not saved."
  }
  if (field.type === 'geo')
    return "Couldn't read that as a location. Not saved."
  return "Couldn't read that. Not saved."
}

/** Attach / replace / remove for file and file_list fields. Picking or
 * dropping a file uploads it and saves the record straight away, with live
 * progress, so an upload behaves like any other edit. The only question asked
 * is when a file would go: removing one, or replacing one (which removes the
 * current file). The file's type and size are checked first, so a file the
 * field won't take is refused before anything is uploaded. */
/** A refused save as the words shown under the field: the field error civex
 * answered, in plain language (`fieldSaveErrors`); anything else as it is. */
function refusalOf(err: unknown, field: Field): unknown {
  if (!(err instanceof ApiError)) return err
  const said = fieldSaveErrors(err, [field.name], field.name)
  return new Error(said[field.name]?.message ?? err.message)
}

/** What to call an attached file: its name, else a short hash. */
export function shownName(file: {
  resolved_filename?: string
  filename?: string
  sha256: string
}): string {
  return (
    file.resolved_filename?.trim() ||
    file.filename?.trim() ||
    file.sha256.slice(0, 8)
  )
}

function FileControl({
  field,
  value,
  onSave,
  fileSaver,
  holdFiles,
}: {
  field: Field
  value: unknown
  onSave: (value: unknown | undefined) => void
  /** Saves the record with each file as one request; `onSave` is then not
   * called for files, since the record is already saved. */
  fileSaver?: FileSaver
  /** Keep chosen files in the browser (`PendingFile`) instead of storing
   * them: a record that doesn't exist yet sends them with its creation. */
  holdFiles?: boolean
}) {
  const multiple = field.type === 'file_list'
  const items: (FileRef | PendingFile)[] = multiple
    ? fileListOf<FileRef | PendingFile>(value)
    : value
      ? [value as FileRef | PendingFile]
      : []
  const refs = items.filter((r): r is FileRef => !isPendingFile(r))
  const [error, setError] = useState<string | null>(null)
  // A file waiting on "are you sure": one to remove, or a replacement to swap in.
  const [removing, setRemoving] = useState<FileRef | null>(null)
  const [replacement, setReplacement] = useState<File | null>(null)
  const collectionId = useUploadCollection()
  // With a saver, each file is one request that stores it and saves the
  // record; a refusal is answered as the field's error, in plain words.
  const sender = useMemo<FileSender | undefined>(
    () =>
      fileSaver
        ? async (file, onProgress, signal) => {
            let record
            try {
              record = await fileSaver(field, file, onProgress, signal)
            } catch (err) {
              throw refusalOf(err, field)
            }
            const saved = record.data[field.name]
            const list = Array.isArray(saved) ? saved : saved ? [saved] : []
            return list[list.length - 1] as FileRef
          }
        : undefined,
    [fileSaver, field],
  )
  const { uploading, run } = useFileUploads(collectionId, sender)
  const { can, why } = usePermissions()
  const cannotAdd = can('add_files') ? undefined : why('add_files')
  const { accept, maxSize } = toInputProps(field)
  const label = displayLabel(field.name, field.label)

  async function attach(files: File[]) {
    setError(null)
    for (const f of files) {
      const problem =
        acceptProblem(f.name, f.type, accept) ?? sizeProblem(f.size, maxSize)
      if (problem) {
        setError(`${f.name}: ${problem}`)
        return
      }
    }
    if (holdFiles) {
      // Nothing is stored until the record is added.
      const pending = files.map(pendingFile)
      onSave(multiple ? [...items, ...pending] : pending[0])
      return
    }
    try {
      // Files that finished are kept, whether the batch was cancelled or
      // stopped on one that couldn't be added (`UploadStopped` offers the rest).
      const { refs: done } = await run(files, (rest) => void attach(rest))
      // With a saver the record was saved with each file as it went in.
      if (done.length && !fileSaver)
        onSave(multiple ? [...refs, ...done] : done[0])
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't add the file")
    }
  }

  function pick(files: File[]) {
    // Replacing removes the current file, so that one is confirmed.
    if (!multiple && items.length && !isPendingFile(items[0]))
      setReplacement(files[0])
    else void attach(files)
  }

  function remove(sha256: string) {
    const rest = items.filter((r) => isPendingFile(r) || r.sha256 !== sha256)
    onSave(multiple ? rest : undefined)
  }

  function removePending(index: number) {
    const rest = items.filter((_, i) => i !== index)
    onSave(multiple ? rest : undefined)
  }

  return (
    <div className="space-y-2">
      {items.map((item, i) =>
        isPendingFile(item) ? (
          <div
            key={`pending-${i}`}
            className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-fg"
            data-testid="pending-file"
          >
            <Paperclip size={14} className="shrink-0 text-fg-muted" />
            <span
              className="min-w-0 flex-1 basis-40 truncate"
              title={item.filename}
            >
              {item.filename}
            </span>
            <span className="shrink-0 text-xs text-fg-muted">
              {formatSize(item.size)}
            </span>
            <span className="shrink-0 rounded-full bg-canvas-inset px-2 py-0.5 text-xs text-fg-muted">
              not added yet
            </span>
            <IconButton
              icon={X}
              variant="danger"
              onClick={() => removePending(i)}
              aria-label={`Remove ${item.filename}`}
            />
          </div>
        ) : (
          <div
            key={item.sha256}
            className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-fg"
          >
            <div className="flex min-w-0 flex-1 basis-40 items-center gap-2">
              <Paperclip size={14} className="shrink-0 text-fg-muted" />
              <FileLink
                file={item}
                className="min-w-0 truncate text-accent hover:underline"
                title={`${shownName(item)} · Download · ${formatSize(item.size)}`}
              >
                {shownName(item)}
              </FileLink>
            </div>
            <span className="shrink-0 text-xs text-fg-muted">
              {formatSize(item.size)}
            </span>
            <FileLocationChip file={item} />
            <IconButton
              icon={X}
              variant="danger"
              onClick={() => setRemoving(item)}
              aria-label={`Remove ${shownName(item)}`}
            />
          </div>
        ),
      )}
      <FileDropZone
        compact
        multiple={multiple}
        accept={accept}
        disabled={uploading || !!cannotAdd}
        title={cannotAdd}
        inputLabel={`Add ${label}`}
        onFiles={pick}
      >
        {multiple ? 'Add files' : items.length ? 'Replace' : 'Add file'}
      </FileDropZone>
      <Problem of={error} className="text-xs" />

      {removing && (
        <ConfirmDialog
          title="Remove file"
          confirmLabel="Remove file"
          variant="danger"
          body={
            <p className="text-sm">
              Remove{' '}
              <strong>{removing.resolved_filename ?? removing.filename}</strong>{' '}
              from this record?
            </p>
          }
          onConfirm={() => {
            remove(removing.sha256)
            setRemoving(null)
          }}
          onClose={() => setRemoving(null)}
        />
      )}
      {replacement && refs[0] && (
        <ConfirmDialog
          title="Replace file"
          confirmLabel="Replace file"
          variant="danger"
          body={
            <p className="text-sm">
              Replace{' '}
              <strong>{refs[0].resolved_filename ?? refs[0].filename}</strong>{' '}
              with <strong>{replacement.name}</strong>? The current file is
              removed from this record.
            </p>
          }
          onConfirm={() => {
            const file = replacement
            setReplacement(null)
            void attach([file])
          }}
          onClose={() => setReplacement(null)}
        />
      )}
    </div>
  )
}

/** One field's value; click it to edit in place. */
/** One field's value, edited in place: click it, change it, Enter or leave to
 * save. The record page's grid and the merge view's result column are both it. */
export function EditableValue({
  field,
  value,
  referenceLabels,
  referenceCollections,
  onSave,
  fileSaver,
  holdFiles,
}: {
  field: Field
  value: unknown
  referenceLabels?: Record<string, string | null> | null
  referenceCollections?: Record<string, string> | null
  /** The value to save (`undefined` clears it), and the value shown when
   * the edit began, which the save is checked against. */
  onSave: (value: unknown | undefined, seen: unknown) => void
  fileSaver?: FileSaver
  holdFiles?: boolean
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<unknown>(value)
  // Why the last edit was dropped (text that isn't a number, say).
  const [refused, setRefused] = useState<string | null>(null)
  const editor = useRef<HTMLDivElement>(null)
  const display = useRef<HTMLDivElement>(null)
  const done = useRef(false)
  // The edit was ended from the keyboard: focus goes back to the value, not
  // to the top of the page.
  const refocus = useRef(false)
  // What the field showed when editing began: a refetch while the editor is
  // open must not hide a change someone else made meanwhile.
  const seen = useRef<unknown>(value)
  // A control that saves at once saves on top of what it shows.
  const saveNow = (v: unknown | undefined) => onSave(v, value)

  useEffect(() => {
    if (!editing) {
      if (refocus.current) display.current?.focus()
      refocus.current = false
      return
    }
    editor.current
      ?.querySelector<HTMLElement>('input:not([type=hidden]),select,textarea')
      ?.focus()
  }, [editing])

  function start() {
    done.current = false
    refocus.current = false
    seen.current = value
    setRefused(null)
    setDraft(value)
    setEditing(true)
  }
  function finish(next: unknown = draft) {
    if (done.current) return
    done.current = true
    // A number input holding text that isn't a number reports '' for it,
    // which would otherwise read as "clear this field".
    const unread =
      editor.current?.querySelector('input')?.validity?.badInput === true
    setEditing(false)
    const saved = unread ? null : toSaved(field, next)
    if (saved === null) {
      // Dropped, and said so: what is stored stays as it was. (Nothing to
      // say when nothing was typed over a stored value that reads badly.)
      if (unread || !sameValue(next, value))
        setRefused(refusedDraft(field, next))
      return
    }
    if (sameValue(saved, value)) return
    onSave(saved, seen.current)
  }
  function cancel() {
    done.current = true
    setEditing(false)
  }

  if (field.type === 'file' || field.type === 'file_list')
    return (
      <FileControl
        field={field}
        value={value}
        onSave={saveNow}
        fileSaver={fileSaver}
        holdFiles={holdFiles}
      />
    )

  if (field.type === 'reference' || field.type === 'reference_list')
    return (
      <ReferenceChips
        field={field}
        value={value}
        labels={referenceLabels}
        collections={referenceCollections}
        onSave={saveNow}
      />
    )

  if (field.type === 'boolean')
    return (
      <label className="inline-flex items-center gap-2 cursor-pointer">
        <Checkbox
          checked={value === true}
          aria-label={displayLabel(field.name, field.label)}
          onChange={(e) => saveNow(e.target.checked)}
        />
        <span className="text-fg">{String(value === true)}</span>
      </label>
    )

  if (editing)
    return (
      <div
        ref={editor}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) finish()
        }}
        // A click on one of the editor's own buttons (the calendar, "Edit on
        // map…") keeps focus in the input: where a click does not focus a
        // button (Safari), the input's blur would end the edit first.
        onMouseDown={(e) => {
          if ((e.target as HTMLElement).closest('button')) e.preventDefault()
        }}
        onKeyDown={(e) => {
          const target = e.target as HTMLElement
          // Keys pressed in the map dialog are the dialog's own.
          if (target.closest('dialog')) return
          if (e.key === 'Escape') {
            refocus.current = true
            cancel()
          } else if (
            e.key === 'Enter' &&
            COMMIT_ON_ENTER.has(field.type) &&
            // Enter on a button (the calendar, a tip) presses that button.
            target instanceof HTMLInputElement
          ) {
            e.preventDefault()
            refocus.current = true
            finish()
          }
        }}
      >
        <DynamicField
          field={field}
          value={draft}
          onChange={(v) => {
            setDraft(v)
            // A pick from a list commits at once; everything else commits
            // when focus leaves the row (or on Enter for single-line inputs).
            const choice =
              field.type === 'string' && toInputProps(field).choices?.length
            if (choice) {
              refocus.current = true
              finish(v)
            }
          }}
          aria-invalid={undefined}
        />
      </div>
    )

  return (
    <>
      <div
        ref={display}
        role="button"
        tabIndex={0}
        title="Click to edit"
        onClick={(e) => {
          if ((e.target as HTMLElement).closest('a,button')) return
          start()
        }}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'Enter') start()
          else if (e.key === ' ') {
            // A button answers Space too (and the page must not scroll).
            e.preventDefault()
            start()
          }
        }}
        className="-mx-2 min-h-8 rounded-md px-2 py-1 cursor-text hover:bg-canvas-inset focus-visible:bg-canvas-inset"
      >
        <FieldValue
          value={value}
          field={field}
          referenceLabels={referenceLabels}
          referenceCollections={referenceCollections}
        />
      </div>
      {refused && (
        <p role="alert" className="mt-1 font-sans text-xs text-danger">
          {refused}
        </p>
      )}
    </>
  )
}

/** What the schema demands of a field, as short phrases: "0–100", "≤ 5 MB".
 * (That a value is read from a file's name is not said here: it is the
 * schema's business, and the value can be edited like any other.) */
export function restrictionHints(field: Field): string[] {
  const r = (field.restrictions ?? {}) as Record<string, unknown>
  const hints: string[] = []
  const range = (lo: unknown, hi: unknown, from = '≥', to = '≤') => {
    if (lo !== undefined && hi !== undefined) hints.push(`${lo} – ${hi}`)
    else if (lo !== undefined) hints.push(`${from} ${lo}`)
    else if (hi !== undefined) hints.push(`${to} ${hi}`)
  }
  // A bound's day in the chosen pattern; a datetime's in the field's own zone.
  const day = (v: unknown) =>
    field.type === 'date'
      ? formatDate(String(v))
      : formatInstantDate(
          String(v),
          typeof r.timezone === 'string' ? r.timezone : null,
        )
  switch (field.type) {
    case 'integer':
    case 'float':
      range(r.min, r.max)
      if (typeof r.unit === 'string' && r.unit) hints.push(`in ${r.unit}`)
      break
    case 'geo':
      if (Array.isArray(r.geometry_types) && r.geometry_types.length)
        hints.push((r.geometry_types as string[]).join(', '))
      if (Array.isArray(r.bbox)) hints.push('limited area')
      break
    case 'date':
    case 'datetime':
      range(
        r.min !== undefined ? day(r.min) : undefined,
        r.max !== undefined ? day(r.max) : undefined,
        'from',
        'until',
      )
      break
    case 'string':
    case 'longtext':
      if (Array.isArray(r.choices) && r.choices.length)
        hints.push(`one of ${(r.choices as string[]).join(', ')}`)
      if (r.max_length !== undefined) hints.push(`≤ ${r.max_length} chars`)
      break
    case 'file':
    case 'file_list':
      if (r.accept) hints.push(`${r.accept}`)
      if (r.max_size !== undefined)
        hints.push(`≤ ${formatBytes(Number(r.max_size))}`)
      break
    case 'reference':
    case 'reference_list':
      if (typeof r.schema === 'string') hints.push(`→ ${r.schema}`)
      break
  }
  return hints
}

/** A record's field values as plain rows -- label left, value right -- where
 * clicking a value edits just that field and saves it on Enter or when focus
 * moves away (Escape cancels). File fields have attach / replace / remove
 * buttons instead. */
export function RecordFieldGrid({
  fields,
  data,
  referenceLabels,
  referenceCollections,
  onSave,
  errors,
  onDismissError,
  extra,
  marked,
  readOnly,
  footer,
  fileSaver,
  holdFiles,
  computed,
}: {
  fields: Field[]
  data: Record<string, unknown>
  /** The record's formula fields as worked out when it was read (`derived`)
   * and why any is blank (`formula_errors`); without it (a record not added
   * yet) a formula says it is worked out once there is a record. */
  computed?: {
    values?: Record<string, unknown> | null
    errors?: Record<string, string> | null
  }
  /** Stores a file into a field and saves the record as one request (the
   * record page); without it a file is saved through `onSave`. */
  fileSaver?: FileSaver
  /** Hold chosen files in the browser until the record is added (a new
   * record); they reach `onSave` as `PendingFile`s. */
  holdFiles?: boolean
  /** Why this person may not change the record: values are shown, not edited. */
  readOnly?: string
  referenceLabels?: Record<string, string | null> | null
  referenceCollections?: Record<string, string> | null
  /** `undefined` clears the field. */
  /** `seen`: the value shown when the edit began (see `EditableValue`). */
  onSave: (name: string, value: unknown | undefined, seen: unknown) => void
  /** Why the last save of a field failed, shown right under that field. */
  errors?: Record<string, FieldSaveError>
  onDismissError?: (field: string) => void
  /** Extra content under a field's value (e.g. the filename extractor). */
  extra?: (field: Field) => ReactNode
  /** Fields (by name) to draw attention to, such as ones a sync did not take. */
  marked?: ReadonlySet<string>
  /** Under the rows: the "+ Add field" row on a record form. */
  footer?: ReactNode
}) {
  return (
    <>
      {/* On a phone a label sits above its value: beside it, the value (and
          its editor) would be left a third of the screen. */}
      <dl className="grid grid-cols-1 items-start gap-x-6 gap-y-3 sm:grid-cols-[minmax(8rem,14rem)_1fr]">
        {fields.map((field) => {
          const numeric = field.type === 'integer' || field.type === 'float'
          const hints = restrictionHints(field)
          return (
            <div key={field.name} className="min-w-0 sm:contents">
              <dt
                className={`pt-1 ${marked?.has(field.name) ? '-ml-2 border-l-2 border-attention pl-2' : ''}`}
                data-marked={marked?.has(field.name) ? 'true' : undefined}
                title={`${field.name} (${field.type})`}
              >
                <span className="text-fg-muted">
                  {displayLabel(field.name, field.label)}
                </span>
                {field.required && (
                  <span
                    className="ml-1 text-attention"
                    title="Required"
                    aria-label="required"
                  >
                    *
                  </span>
                )}
                {hints.length > 0 && (
                  <span className="block text-xs text-fg-subtle">
                    {hints.join(' · ')}
                  </span>
                )}
              </dt>
              <dd
                className={`min-w-0 break-words text-fg ${numeric ? 'font-mono' : ''}`}
              >
                {field.type === 'formula' ? (
                  <FormulaValue field={field} computed={computed} />
                ) : readOnly ? (
                  <div className="min-h-8 py-1" title={readOnly}>
                    <FieldValue
                      value={data[field.name]}
                      field={field}
                      referenceLabels={referenceLabels}
                      referenceCollections={referenceCollections}
                    />
                  </div>
                ) : (
                  <EditableValue
                    field={field}
                    value={data[field.name]}
                    referenceLabels={referenceLabels}
                    referenceCollections={referenceCollections}
                    onSave={(v, seen) => onSave(field.name, v, seen)}
                    fileSaver={fileSaver}
                    holdFiles={holdFiles}
                  />
                )}
                {field.type === 'geo' && isGeometry(data[field.name]) && (
                  <LocatorMap
                    bbox={
                      Array.isArray(field.restrictions?.bbox)
                        ? (field.restrictions.bbox as number[])
                        : null
                    }
                    location={data[field.name] as Geometry}
                    className="mt-2 max-w-xs"
                  />
                )}
                {extra?.(field)}
                {errors?.[field.name] && (
                  <div className="mt-1 flex items-start gap-2 rounded-md border border-danger-subtle-border bg-danger-subtle px-3 py-2">
                    <div className="min-w-0 flex-1 font-sans">
                      <FormError
                        message={errors[field.name].message}
                        technical={errors[field.name].technical}
                      />
                    </div>
                    {onDismissError && (
                      <IconButton
                        icon={X}
                        variant="danger"
                        onClick={() => onDismissError(field.name)}
                        aria-label="Dismiss error"
                      />
                    )}
                  </div>
                )}
              </dd>
            </div>
          )
        })}
      </dl>
      {footer}
    </>
  )
}

/** A formula field on a record: shown, never edited, with the formula on
 * hover, and why it is blank when it can't be worked out. */
function FormulaValue({
  field,
  computed,
}: {
  field: Field
  computed?: {
    values?: Record<string, unknown> | null
    errors?: Record<string, string> | null
  }
}) {
  const expression = String(field.restrictions?.expression ?? '')
  const problem = computed?.errors?.[field.name]
  return (
    <div className="min-h-8 py-1">
      <Tooltip content={`Worked out: ${expression}`}>
        <span className="inline-flex items-baseline gap-1.5">
          {computed ? (
            <FieldValue value={computed.values?.[field.name]} field={field} />
          ) : (
            <span className="font-sans text-fg-subtle">
              Worked out once the record is added
            </span>
          )}
          <span className="font-sans text-xs text-fg-subtle">ƒ</span>
        </span>
      </Tooltip>
      {problem && (
        <p className="font-sans text-xs text-warning">Blank: {problem}</p>
      )}
    </div>
  )
}
