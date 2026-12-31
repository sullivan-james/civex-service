import { useState } from 'react'
import { FilterBuilder } from '../../views/FilterBuilder'
import {
  toWireFilterTree,
  wireToRootGroup,
  type FilterGroupNode,
  type FilterTreeWire,
} from '../../../utils/filterTree'
import { filterableFields } from '../../../utils/hierarchy'
import type { Schema } from '../../../api/schemas'

/** The filter on the records a schedule starts the workflow on. The tree is
 * kept here while it is edited (its nodes carry ids) and written out as the
 * workflow's `where`. */
export function WhereFilter({
  schema,
  schemas,
  value,
  onChange,
}: {
  schema: Schema
  schemas: Schema[]
  value: FilterTreeWire | null
  onChange: (wire: FilterTreeWire | null) => void
}) {
  // The tree holds what `where` can't yet (a condition half made), so it is
  // drawn again from the value only when that changed elsewhere (Discard), not
  // when it comes back from being written here (`ours`).
  const key = JSON.stringify(value)
  const [kept, setKept] = useState<{
    root: FilterGroupNode
    key: string
    ours: boolean
  }>(() => ({ root: wireToRootGroup(value), key, ours: false }))
  if (kept.key !== key)
    setKept({
      root: kept.ours ? kept.root : wireToRootGroup(value),
      key,
      ours: false,
    })
  return (
    <FilterBuilder
      root={kept.root}
      fields={filterableFields(schema, schemas)}
      onChange={(next) => {
        const wire = toWireFilterTree(next)
        setKept({ root: next, key, ours: JSON.stringify(wire) !== key })
        onChange(wire)
      }}
    />
  )
}
