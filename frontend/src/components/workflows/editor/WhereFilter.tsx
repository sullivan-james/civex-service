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
  const [root, setRoot] = useState<FilterGroupNode>(() =>
    wireToRootGroup(value),
  )
  return (
    <FilterBuilder
      root={root}
      fields={filterableFields(schema, schemas)}
      onChange={(next) => {
        setRoot(next)
        onChange(toWireFilterTree(next))
      }}
    />
  )
}
