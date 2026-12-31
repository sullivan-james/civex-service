import type { Look, Tree } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { plural } from '../../utils/charts'
import { displayLabel } from '../../utils/naming'

/** What the server makes of the folders, with the tree it was asked about. */
export type Looked = Look & { tree: Tree }

export const NEW_FIELD = 'new field'
export const NEW_KIND = 'new kind'

export const counted = (n: number, what: string) =>
  `${n.toLocaleString()} ${n === 1 ? what.toLowerCase() : plural(what)}`
export const labelOf = (kind: string, schemas: Schema[]) =>
  displayLabel(kind, schemas.find((s) => s.name === kind)?.label ?? null)
export const fieldLabel = (id: string, schemas: Schema[]) => {
  const [kind, name] = id.split('.')
  const f = schemas
    .find((s) => s.name === kind)
    ?.fields.find((x) => x.name === name)
  return displayLabel(name, f?.label ?? null)
}
