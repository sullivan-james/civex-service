import type { ImportColumn, ImportSheet } from '../../api/imports'
import type { Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import {
  Button,
  DataTable,
  FormError,
  SegmentedControl,
  Select,
  Options,
  SelectField,
  TextField,
} from '../ui'
import {
  IMPORT_TYPES,
  LEAVE_OUT,
  NEW_FIELD,
  matchable,
  type Choices,
  type ColumnSetting,
  type Target,
} from './importPlan'

const NEW_KIND = '__new_kind__'

/** Where each column goes: the kind of record, then one row per column with
 * what it holds and where it should go, and how a row finds the record it
 * stands for. */
export function ColumnsStep({
  choices,
  topLevel,
  onTarget,
  places,
  place,
  onPlace,
  onSheet,
  reading,
  onSettings,
  onMatch,
  onIfExists,
  problem,
  error,
  onBack,
  onNext,
}: {
  choices: Choices
  topLevel: Schema[]
  onTarget: (t: Target) => void
  /** The collections to choose from, when the collection is chosen here. */
  places?: string[]
  place: { name: string; isNew: boolean }
  onPlace: (p: { name: string; isNew: boolean }) => void
  onSheet: (name: string) => void
  /** The sheet being read, whose columns are not here yet. */
  reading: string | null
  onSettings: (s: ColumnSetting[]) => void
  onMatch: (heading: string) => void
  onIfExists: (v: Choices['ifExists']) => void
  problem: string | null
  error: string | null
  onBack: () => void
  onNext: () => void
}) {
  const { sheet, target, schema, settings } = choices
  const keys = matchable(sheet.columns, settings, schema)

  function setOne(i: number, patch: Partial<ColumnSetting>) {
    const next = settings.map((s, j) => (j === i ? { ...s, ...patch } : s))
    onSettings(next)
    // A column that is left out, or whose type can't be matched, can't match.
    if (
      choices.match === sheet.columns[i].heading &&
      !matchable(sheet.columns, next, schema).includes(sheet.columns[i])
    )
      onMatch('')
  }

  return (
    <div className="space-y-6">
      <h2 className="text-base font-semibold text-fg">
        Where do the columns go?
      </h2>
      <p className="text-sm text-fg-muted">
        {choices.filename}: {sheet.total.toLocaleString()} rows
      </p>

      <div className="flex flex-wrap items-end gap-4">
        {places && (
          <>
            <SelectField
              label="Collection"
              value={place.isNew ? NEW_KIND : place.name}
              onValue={(v) =>
                onPlace(
                  v === NEW_KIND
                    ? { name: '', isNew: true }
                    : { name: v, isNew: false },
                )
              }
            >
              <Options of={places} />
              <option value={NEW_KIND}>A new collection</option>
            </SelectField>
            {place.isNew && (
              <TextField
                label="Collection name"
                value={place.name}
                onValue={(v) => onPlace({ name: v, isNew: true })}
              />
            )}
          </>
        )}
        <SelectField
          label="Put the rows in"
          value={target.kind === 'existing' ? target.name : NEW_KIND}
          onValue={(v) =>
            onTarget(
              v === NEW_KIND
                ? { kind: 'new', label: '' }
                : { kind: 'existing', name: v },
            )
          }
        >
          <Options
            of={topLevel}
            by={(s) => [s.name, displayLabel(s.name, s.label)]}
          />
          <option value={NEW_KIND}>A new kind of record</option>
        </SelectField>
        {target.kind === 'new' && (
          <TextField
            label="Name"
            value={target.label}
            onValue={(v) => onTarget({ kind: 'new', label: v })}
            aria-label="Name of the new kind of record"
          />
        )}
        {sheet.sheets.length > 1 && (
          <SelectField
            label="Sheet"
            value={reading ?? sheet.sheet ?? ''}
            onValue={onSheet}
          >
            <Options of={sheet.sheets} />
          </SelectField>
        )}
      </div>

      <DataTable
        layout="auto"
        getRowId={(c) => c.heading}
        rows={sheet.columns}
        columns={[
          {
            key: 'column',
            header: 'Column',
            render: (c) => <span className="font-medium">{c.label}</span>,
          },
          {
            key: 'first',
            header: 'First rows',
            render: (c) => (
              <span className="text-fg-muted">
                {firstRows(sheet, c).join(', ')}
              </span>
            ),
          },
          {
            key: 'goes',
            header: 'Goes in',
            render: (c) => {
              const i = sheet.columns.indexOf(c)
              return (
                <Select
                  size="sm"
                  aria-label={`Where ${c.label} goes`}
                  value={settings[i].goesIn}
                  onValue={(v) => setOne(i, { goesIn: v })}
                >
                  <option value={NEW_FIELD}>A new field</option>
                  <Options
                    of={schema?.fields ?? []}
                    by={(f) => [f.name, displayLabel(f.name, f.label)]}
                  />
                  <option value={LEAVE_OUT}>Leave out</option>
                </Select>
              )
            },
          },
          {
            key: 'as',
            header: 'As',
            render: (c) => {
              const i = sheet.columns.indexOf(c)
              return settings[i].goesIn === NEW_FIELD ? (
                <Select
                  size="sm"
                  aria-label={`What ${c.label} holds`}
                  value={settings[i].dtype}
                  onValue={(v) => setOne(i, { dtype: v })}
                >
                  <Options of={IMPORT_TYPES} />
                </Select>
              ) : null
            },
          },
        ]}
      />

      <div className="space-y-3">
        <SelectField
          label="A row is a record already saved when this matches"
          value={choices.match}
          onValue={onMatch}
        >
          <option value="">Nothing: every row is a new record</option>
          <Options of={keys} by={(c) => [c.heading, c.label]} />
        </SelectField>
        {choices.match && (
          <SegmentedControl
            label="If a matching record is saved"
            value={choices.ifExists === 'add_new' ? 'update' : choices.ifExists}
            onChange={onIfExists}
            options={[
              { value: 'update', label: 'Update it' },
              { value: 'skip', label: 'Leave it' },
            ]}
          />
        )}
      </div>

      <FormError message={error} />
      <div className="flex items-center gap-2">
        <Button onClick={onBack}>Back</Button>
        <Button
          variant="primary"
          onClick={onNext}
          disabled={problem !== null || reading !== null}
          title={problem ?? undefined}
        >
          Check
        </Button>
        {reading !== null ? (
          <span role="status" className="text-sm text-fg-muted">
            Reading the sheet…
          </span>
        ) : (
          problem && <span className="text-sm text-fg-muted">{problem}</span>
        )}
      </div>
    </div>
  )
}

/** The first few values a column holds, for telling it apart. */
function firstRows(sheet: ImportSheet, column: ImportColumn): string[] {
  const at = sheet.columns.indexOf(column)
  return sheet.rows
    .map((r) => r[at])
    .filter((v) => v !== undefined && v !== '')
    .slice(0, 3)
}
