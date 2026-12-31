import { useMemo, useState } from 'react'
import type { Given, LevelCheck } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { bulkEditableFields } from '../../utils/bulkEdit'
import { displayLabel } from '../../utils/naming'
import { FieldChanges } from '../records/FieldChanges'
import {
  changesOf,
  firstRows,
  type ChangeRow,
} from '../records/fieldChangeRows'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import { FormDialog, Button, DataTable, Disclosure } from '../ui'
import { ALL, giveRecord, giveValues, shown, stillNeeds } from './plan'

/** One kind above the files': which of its records are new, what those still
 * need (set for the ticked ones, or all), and which record a folder is when
 * it is one already there. */
export function LevelTable({
  level,
  schema,
  collection,
  names,
  given,
  read = [],
  onGiven,
}: {
  level: LevelCheck
  schema: Schema
  collection: string
  /** The names of the records above, by key. */
  names: Map<string, string>
  given: Given
  /** Its fields the names of folders and files give, so not set here unless
   * some lack them. */
  read?: string[]
  /** `again`: the records under it may be others, so check again. */
  onGiven: (next: Given, again: boolean) => void
}) {
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [setting, setSetting] = useState(false)
  const own = given[level.kind] ?? {}
  const news = level.records.filter((r) => !r.record_id)
  const label = (name: string) =>
    displayLabel(
      name,
      schema.fields.find((f) => f.name === name)?.label ?? null,
    )
  const counted = level.records.length > 0
  const all = [...new Set(news.flatMap((r) => stillNeeds(level, r.key, given)))]
  const alike = news.every(
    (r) => stillNeeds(level, r.key, given).length === all.length,
  )
  const missing = counted ? all : stillNeeds(level, ALL, given)
  const ids = level.records.map((r) => r.key)
  const toggle = (id: string) =>
    setTicked((s) => {
      const next = new Set(s)
      if (!next.delete(id)) next.add(id)
      return next
    })

  return (
    <Disclosure
      defaultOpen={level.needs.length > 0}
      summary={
        <span className="flex flex-wrap items-center gap-x-3">
          <span className="font-medium">
            {displayLabel(schema.name, schema.label)}
          </span>
          {counted && (
            <span className="text-fg-muted">
              {level.new.toLocaleString()} new · {level.there.toLocaleString()}{' '}
              already there
            </span>
          )}
          {missing.length > 0 && (
            <span className="text-attention">
              Needs {missing.map(label).join(', ')}
            </span>
          )}
        </span>
      }
    >
      <div className="space-y-3 p-3">
        {(news.length > 0 || !counted) && (
          <Button size="sm" onClick={() => setSetting(true)}>
            {ticked.size
              ? `Set values for ${ticked.size}`
              : 'Set values for all'}
          </Button>
        )}
        {counted && (
          <DataTable
            rows={level.records}
            getRowId={(r) => r.key}
            maxHeight="20rem"
            selection={{
              selected: ticked,
              onToggle: toggle,
              onToggleAll: () =>
                setTicked(new Set(ticked.size === ids.length ? [] : ids)),
            }}
            columns={[
              { key: 'name', header: 'Folder', render: (r) => shown(r.name) },
              ...(level.records.some((r) => r.inside)
                ? [
                    {
                      key: 'inside',
                      header: 'In',
                      render: (r: LevelCheck['records'][number]) =>
                        shown(names.get(r.inside)),
                    },
                  ]
                : []),
              {
                key: 'needs',
                header: 'Record',
                render: (r) => {
                  if (r.record_id) return 'Already there'
                  const needs = stillNeeds(level, r.key, given)
                  // What they all need is said above.
                  return needs.length && !alike ? (
                    <span className="text-attention">
                      New, needs {needs.map(label).join(', ')}
                    </span>
                  ) : (
                    'New'
                  )
                },
              },
              {
                key: 'is',
                header: 'Use an existing one',
                render: (r) =>
                  !r.record_id || own[r.key]?.id ? (
                    <RecordSearchPicker
                      schemaName={level.kind}
                      collection={collection}
                      placeholder="Search…"
                      aria-label={`Record for ${r.name}`}
                      value={own[r.key]?.id}
                      onChange={(id) => {
                        if (id !== own[r.key]?.id)
                          onGiven(
                            giveRecord(given, level.kind, r.key, id),
                            true,
                          )
                      }}
                    />
                  ) : null,
              },
            ]}
          />
        )}
      </div>
      {setting && (
        <SetValues
          schema={schema}
          title={
            ticked.size
              ? `Set values for ${ticked.size}`
              : 'Set values for all new ones'
          }
          first={missing}
          read={read}
          onClose={() => setSetting(false)}
          onSet={(values) => {
            const keys = ticked.size ? [...ticked] : [ALL]
            onGiven(giveValues(given, level.kind, keys, values), false)
            setSetting(false)
            setTicked(new Set())
          }}
        />
      )}
    </Disclosure>
  )
}

function SetValues({
  schema,
  title,
  first,
  read,
  onClose,
  onSet,
}: {
  schema: Schema
  title: string
  first: string[]
  read: string[]
  onClose: () => void
  onSet: (values: Record<string, unknown>) => void
}) {
  const fields = useMemo(
    () =>
      bulkEditableFields(schema).filter(
        (f) => !read.includes(f.name) || first.includes(f.name),
      ),
    [schema, read, first],
  )
  const wanted = fields.filter((f) => first.includes(f.name))
  const [rows, setRows] = useState<ChangeRow[]>(() =>
    firstRows(wanted.length ? wanted : fields.slice(0, 1)),
  )
  const values = changesOf(rows, new Map(fields.map((f) => [f.name, f])))
  return (
    <FormDialog
      title={title}
      size="md"
      onClose={onClose}
      className="space-y-4"
      action={{
        label: 'Set',
        disabled: !values,
        onClick: () => values && onSet(values),
      }}
    >
      <FieldChanges fields={fields} rows={rows} onRows={setRows} />
    </FormDialog>
  )
}
