import { useState } from 'react'
import type { Field } from '../../api/schemas'
import { utcToZonedLocal, datetimeInputToWire } from '../../utils/dates'
import { useFieldTimeZone } from './timeZoneContext'
import { precisionHelp } from '../../utils/partialDates'
import { toInputProps } from '../../utils/restrictions'
import {
  Button,
  Checkbox,
  DateInput,
  DateTimeInput,
  InfoTip,
  Input,
  Select,
  Textarea,
  Options,
  Problem,
} from '../ui'
import { displayLabel } from '../../utils/naming'
import {
  exampleWithUnit,
  parseQuantity,
  tidy,
  toFieldUnit,
} from '../../utils/units'
import {
  describeBbox,
  editableText,
  isGeometry,
  locationProblem,
  parseLocation,
  spokenPoint,
} from '../../utils/geo'
import { LocatorMap } from '../ui/LocatorMap'
import { GeoEditorModal } from '../geo/GeoEditorModal'
import { useMapSettings } from '../../hooks/useMapSettings'
import {
  RecordSearchPicker,
  MultiRecordSearchPicker,
} from './RecordSearchPicker'

import type { FileRef } from '../../api/files'

export type { FileRef }

interface Props {
  field: Field
  value: unknown
  onChange: (value: unknown) => void
  id?: string
  'aria-describedby'?: string
  'aria-invalid'?: boolean
  /** Overrides the default "Required"/"Optional" hint on text and number
   * inputs, for callers (a filter) where neither word makes sense. */
  placeholder?: string
}

interface InputBase {
  id?: string
  required: boolean
  'aria-describedby'?: string
  'aria-invalid'?: boolean
}

/** A float stored in a unit. Typing "1024 ft" into a metres field stores the
 * converted number; a bare number is taken as already in the field's unit. */
function UnitInput({
  id,
  required,
  value,
  onChange,
  unit,
  min,
  max,
  'aria-describedby': ariaDescribedby,
  'aria-invalid': ariaInvalid,
}: InputBase & {
  value: unknown
  onChange: (value: unknown) => void
  unit: string
  min?: number
  max?: number
}) {
  // What the person typed, kept while it differs from the stored number.
  const [draft, setDraft] = useState<string | null>(null)
  const shown =
    draft ?? (value === undefined || value === null ? '' : String(value))
  const parsed = shown.trim() === '' ? null : toFieldUnit(shown, unit)
  const typedUnit = parseQuantity(shown)?.unit ?? null
  const error = parsed && 'error' in parsed ? parsed.error : null
  const note =
    parsed && 'value' in parsed && typedUnit && typedUnit !== unit
      ? `= ${tidy(parsed.value)} ${unit}`
      : null
  return (
    <div>
      <div className="flex items-center gap-2">
        <Input
          id={id}
          aria-describedby={ariaDescribedby}
          aria-invalid={ariaInvalid || !!error}
          required={required}
          aria-required={required}
          type="text"
          inputMode="decimal"
          value={shown}
          onValue={(v) => {
            const text = v
            setDraft(text)
            const r = text.trim() === '' ? null : toFieldUnit(text, unit)
            if (r === null) onChange('')
            else if ('value' in r) onChange(tidy(r.value))
            else onChange(text) // unreadable: kept so the form can say why
          }}
          onBlur={() => setDraft(null)}
          placeholder={required ? 'Required' : 'Optional'}
          className="w-full"
          data-min={min}
          data-max={max}
        />
        <span className="flex items-center text-sm text-fg-muted">
          {unit}
          <InfoTip side="bottom">
            Stored in {unit}. You can also type a value with its unit, such as{' '}
            {exampleWithUnit(unit)}, and it is converted.
          </InfoTip>
        </span>
      </div>
      {(error ?? note) && (
        <p
          role={error ? 'alert' : undefined}
          className={`mt-1 text-xs ${error ? 'text-danger' : 'text-fg-muted'}`}
        >
          {error ?? note}
        </p>
      )}
    </div>
  )
}

/** A list of tags typed with commas between them. The text is kept as typed
 * while it is being typed: shown from the list alone, a comma or a space
 * just typed would vanish, and a second tag could never be started. */
function TagsInput({
  id,
  required,
  value,
  onChange,
  'aria-describedby': ariaDescribedby,
  'aria-invalid': ariaInvalid,
}: InputBase & {
  value: unknown
  onChange: (value: unknown) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const stored = Array.isArray(value)
    ? (value as string[]).join(', ')
    : typeof value === 'string'
      ? value
      : ''
  return (
    <Input
      id={id}
      aria-describedby={ariaDescribedby}
      aria-invalid={ariaInvalid}
      required={required}
      aria-required={required}
      type="text"
      value={draft ?? stored}
      onValue={(text) => {
        setDraft(text)
        onChange(
          text
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        )
      }}
      onBlur={() => setDraft(null)}
      placeholder="Tags, comma-separated"
      className="w-full"
    />
  )
}

/** A location typed as "latitude, longitude" (or WKT, or GeoJSON). The form
 * value is the GeoJSON object once the text reads as one. Everything a person
 * needs to get it right is shown here: what to type, what it was understood
 * as, whether it breaks the field's rules, and where it falls on a map. */
function GeoInput({
  id,
  required,
  value,
  onChange,
  rules,
  title,
  'aria-describedby': ariaDescribedby,
  'aria-invalid': ariaInvalid,
}: InputBase & {
  value: unknown
  onChange: (value: unknown) => void
  rules: { geometry_types?: unknown; bbox?: unknown }
  title: string
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [mapOpen, setMapOpen] = useState(false)
  const mapSettings = useMapSettings()
  const stored = isGeometry(value)
    ? editableText(value)
    : typeof value === 'string'
      ? value
      : ''
  const shown = draft ?? stored
  const typed = shown.trim() !== ''
  const parsed = typed ? parseLocation(shown) : null
  const unreadable = typed && parsed === null
  const problem = parsed ? locationProblem(parsed, rules) : null
  const box =
    Array.isArray(rules.bbox) && rules.bbox.length === 4
      ? (rules.bbox as number[])
      : null
  const shapes = Array.isArray(rules.geometry_types)
    ? (rules.geometry_types as string[])
    : []
  const helpId = `${id ?? 'geo'}-help`
  return (
    <div className="space-y-2">
      {/* The button goes under the box where there is no room beside it. */}
      <div className="flex flex-wrap items-start gap-2">
        <Input
          id={id}
          aria-describedby={[ariaDescribedby, helpId].filter(Boolean).join(' ')}
          aria-invalid={ariaInvalid || unreadable || !!problem}
          required={required}
          aria-required={required}
          type="text"
          value={shown}
          onValue={(v) => {
            const text = v
            setDraft(text)
            if (text.trim() === '') return onChange('')
            onChange(parseLocation(text) ?? text)
          }}
          onBlur={() => setDraft(null)}
          placeholder="latitude, longitude  e.g. 56.12, -3.41"
          className="min-w-40 flex-1 font-mono"
        />
        <Button size="sm" onClick={() => setMapOpen(true)} className="shrink-0">
          Edit on map…
        </Button>
        <InfoTip side="bottom" label="Other ways to enter a location">
          Latitude then longitude, in degrees; south and west are negative.
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-left">
            <li>
              Copy the coordinates from a map app (right-click a point) and
              paste them here.
            </li>
            <li>
              Well-known text, longitude first:{' '}
              <span className="font-mono">POINT(-3.41 56.12)</span>
            </li>
            <li>
              GeoJSON, for lines and areas:{' '}
              <span className="font-mono">
                {'{"type":"Point","coordinates":[-3.41,56.12]}'}
              </span>
            </li>
            <li>
              A depth or height can be added as a third number in GeoJSON.
            </li>
          </ul>
        </InfoTip>
      </div>
      {mapOpen && (
        <GeoEditorModal
          title={`Location: ${title}`}
          value={isGeometry(value) ? value : parsed}
          rules={rules}
          map={
            mapSettings
              ? {
                  tileUrl: mapSettings.tile_url,
                  attribution: mapSettings.attribution,
                }
              : undefined
          }
          onClose={() => setMapOpen(false)}
          onApply={(g) => {
            setDraft(null)
            onChange(g ?? '')
            setMapOpen(false)
          }}
        />
      )}
      <div id={helpId} className="space-y-1 text-xs text-fg-muted">
        {parsed && !problem && spokenPoint(parsed) && (
          <p className="text-success">Reads as {spokenPoint(parsed)}.</p>
        )}
        {unreadable && (
          <p role="alert" className="text-danger">
            Couldn't read that as a location. Use{' '}
            <span className="font-mono">latitude, longitude</span>, for example{' '}
            <span className="font-mono">56.12, -3.41</span>.
          </p>
        )}
        <Problem of={problem} className="" />
        {(shapes.length > 0 || box) && (
          <p>
            Allowed:{' '}
            {[
              shapes.length ? shapes.join(' or ') : null,
              box ? `within ${describeBbox(box)}` : null,
            ]
              .filter(Boolean)
              .join(', ')}
            .
          </p>
        )}
      </div>
      {(box || parsed) && (
        <LocatorMap bbox={box} location={parsed} className="max-w-sm" />
      )}
    </div>
  )
}

export function DynamicField({
  field,
  value,
  onChange,
  id,
  'aria-describedby': ariaDescribedby,
  'aria-invalid': ariaInvalid,
  placeholder,
}: Props) {
  const timeZone = useFieldTimeZone(field)
  const aria = {
    id,
    'aria-describedby': ariaDescribedby,
    'aria-invalid': ariaInvalid,
  }
  const control = {
    ...aria,
    required: field.required,
    'aria-required': field.required,
    value: (value as string) ?? '',
    onChange: (e: { target: { value: string } }) => onChange(e.target.value),
  }
  const hint = placeholder ?? (field.required ? 'Required' : 'Optional')
  switch (field.type) {
    case 'string': {
      const { choices, maxLength } = toInputProps(field)
      if (choices && choices.length) {
        return (
          <Select {...control} className="w-full">
            {!field.required && <option value="">— optional —</option>}
            <Options of={choices} />
          </Select>
        )
      }
      return (
        <Input
          {...control}
          type="text"
          placeholder={hint}
          maxLength={maxLength}
          className="w-full"
        />
      )
    }

    case 'integer': {
      const { min: rMin, max: rMax } = toInputProps(field)
      return (
        <Input
          {...control}
          type="number"
          step="1"
          min={rMin}
          max={rMax}
          placeholder={hint}
          className="w-full"
        />
      )
    }

    case 'float': {
      const { min: rMin, max: rMax, unit } = toInputProps(field)
      if (unit)
        return (
          <UnitInput
            {...aria}
            required={field.required}
            value={value}
            onChange={onChange}
            unit={unit}
            min={rMin}
            max={rMax}
          />
        )
      return (
        <Input
          {...control}
          type="number"
          step="any"
          min={rMin}
          max={rMax}
          placeholder={hint}
          className="w-full"
        />
      )
    }

    case 'geo':
      return (
        <GeoInput
          {...aria}
          required={field.required}
          value={value}
          onChange={onChange}
          rules={field.restrictions ?? {}}
          title={displayLabel(field.name, field.label)}
        />
      )

    case 'date': {
      const { minDate, maxDate, precision } = toInputProps(field)
      return (
        <DateInput
          {...aria}
          required={field.required}
          value={(value as string) ?? ''}
          min={minDate}
          max={maxDate}
          precision={precision}
          // Only worth saying when a month or a year will do.
          title={
            precision && precision !== 'day'
              ? precisionHelp(precision)
              : undefined
          }
          onChange={onChange}
          className="w-full"
        />
      )
    }

    case 'datetime': {
      const { minDate: rMin, maxDate: rMax } = toInputProps(field, timeZone)
      // A stored instant is shown as wall time in the field's zone; text that
      // isn't one yet (still being typed) goes back and forth as it is.
      const stored = typeof value === 'string' ? value : ''
      const local = /^\d{4}-\d{2}-\d{2}T/.test(stored)
        ? utcToZonedLocal(stored, timeZone) || stored
        : stored
      return (
        <div>
          <DateTimeInput
            {...aria}
            required={field.required}
            value={local}
            min={rMin}
            max={rMax}
            onChange={(next) =>
              onChange(next ? datetimeInputToWire(next, timeZone) : '')
            }
            className="w-full"
          />
          {timeZone && (
            <p className="mt-1 text-xs text-fg-muted">Time in {timeZone}</p>
          )}
        </div>
      )
    }

    case 'boolean':
      return (
        <label
          htmlFor={id}
          className="flex items-center gap-2 text-sm text-fg cursor-pointer select-none"
        >
          <Checkbox
            {...aria}
            checked={(value as boolean) ?? false}
            onChange={(e) => onChange(e.target.checked)}
          />
          {field.required ? (
            <span>Required</span>
          ) : (
            <span className="text-fg-muted">Optional</span>
          )}
        </label>
      )

    case 'longtext':
      return (
        <Textarea
          {...control}
          rows={4}
          placeholder={placeholder}
          className="w-full resize-y"
        />
      )

    case 'url':
      return (
        <Input
          {...control}
          type="url"
          placeholder={
            placeholder ??
            (field.required ? 'https://example.com' : 'Optional URL')
          }
          className="w-full"
        />
      )

    case 'reference_list': {
      const targetSchema = toInputProps(field).targetSchema ?? ''
      const listVal = Array.isArray(value) ? (value as string[]) : []
      return (
        <MultiRecordSearchPicker
          schemaName={targetSchema}
          value={listVal}
          onChange={onChange}
          {...aria}
        />
      )
    }

    case 'tags':
      return (
        <TagsInput
          {...aria}
          required={field.required}
          value={value}
          onChange={onChange}
        />
      )

    case 'reference': {
      const targetSchema = toInputProps(field).targetSchema ?? ''
      return (
        <RecordSearchPicker
          schemaName={targetSchema}
          value={value as string | undefined}
          onChange={onChange}
          {...aria}
          required={field.required}
          placeholder={
            targetSchema ? `Search ${targetSchema} records…` : 'Record ID'
          }
        />
      )
    }

    default:
      return <Input {...control} type="text" className="w-full" />
  }
}
