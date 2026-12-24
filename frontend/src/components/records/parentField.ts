import type { Field, Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'

/** The name the parent's row goes by among a form's values. */
export const PARENT = '__parent__'

/** Choosing the parent is one more row, above the schema's own fields. */
export const parentField = (parent: Schema): Field => ({
  id: PARENT,
  name: PARENT,
  label: `Parent ${displayLabel(parent.name, parent.label)}`,
  type: 'reference',
  required: true,
  restrictions: { schema: parent.name },
  default: null,
  position: -1,
})
