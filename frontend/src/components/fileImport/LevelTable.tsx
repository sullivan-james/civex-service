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
import {
  Button,
  DataTable,
  Disclosure,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
} from '../ui'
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
  onGiven,
}: {
  level: LevelCheck
  schema: Schema
  collection: string
  /** The names of the records above, by key. */
  names: Map<string, string>
  given: Given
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
  onClose,
  onSet,
}: {
  schema: Schema
  title: string
  first: string[]
  onClose: () => void
  onSet: (values: Record<string, unknown>) => void
}) {
  const fields = useMemo(() => bulkEditableFields(schema), [schema])
  const wanted = fields.filter((f) => first.includes(f.name))
  const [rows, setRows] = useState<ChangeRow[]>(() =>
    firstRows(wanted.length ? wanted : fields.slice(0, 1)),
  )
  const values = changesOf(rows, new Map(fields.map((f) => [f.name, f])))
  return (
    <Modal onClose={onClose} size="md">
      <ModalHeader onClose={onClose}>{title}</ModalHeader>
      <ModalBody>
        <div className="space-y-4">
          <FieldChanges fields={fields} rows={rows} onRows={setRows} />
        </div>
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="primary"
          disabled={!values}
          onClick={() => values && onSet(values)}
        >
          Set
        </Button>
      </ModalFooter>
    </Modal>
  )
}
