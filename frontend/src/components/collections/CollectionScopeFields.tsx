import { SelectField } from '../ui'
import type { CollectionScope } from '../../api/collections'

/** The scope input, shared by the create and edit forms. */
export function CollectionScopeFields({
  scope,
  onScopeChange,
}: {
  scope: CollectionScope
  onScopeChange: (scope: CollectionScope) => void
}) {
  return (
    <>
      <SelectField
        label="Scope"
        info="Local: only records in this collection can reference its records. Global: records in any collection can — use it for shared reference data such as species or sites."
        value={scope}
        onValue={(v) => onScopeChange(v as CollectionScope)}
        className="w-full"
      >
        <option value="local">Local — private to this collection</option>
        <option value="global">Global — referenceable from anywhere</option>
      </SelectField>
    </>
  )
}
