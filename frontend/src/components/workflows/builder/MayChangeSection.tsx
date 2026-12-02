import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import { Button, Card, CheckRow, Checkbox, IconButton, Select } from '../../ui'
import { Plus, X } from '../../ui/icons'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import {
  CHANGE_OPS,
  type ChangeOp,
  type MayChangeRule,
} from '../../../utils/workflowModel'

const OP_LABEL: Record<ChangeOp, string> = {
  add: 'Add records',
  update: 'Change fields',
  delete: 'Delete records',
  add_files: 'Add files',
  remove_files: 'Remove files',
}
/** The operations a field list limits. */
const FIELD_OPS: ChangeOp[] = ['update', 'add_files', 'remove_files']

/** "This workflow may change…": the workflow's `may_change` as checklists, and
 * whether its runs wait for review. A run saves only what this allows. */
export function MayChangeSection({
  rules,
  review,
  schemas,
  collections,
  wanted,
  onChange,
  readOnly = false,
}: {
  rules: MayChangeRule[]
  review: boolean
  schemas: Schema[]
  collections: Collection[]
  /** What the last test changed, as rules; null when nothing was tested. */
  wanted: MayChangeRule[] | null
  onChange: (next: { mayChange?: MayChangeRule[]; review?: boolean }) => void
  readOnly?: boolean
}) {
  const set = (i: number, rule: MayChangeRule) =>
    onChange({ mayChange: rules.map((r, j) => (j === i ? rule : r)) })
  const firstKind = schemas[0]?.name
  return (
    <Card>
      <section
        aria-label="This workflow may change"
        className="flex flex-col gap-3"
      >
        <h3 className="text-sm font-semibold">This workflow may change…</h3>
        {rules.length === 0 && (
          <p className="text-sm text-fg-muted">
            Nothing yet. Built-in steps save what they are set to.
          </p>
        )}
        {rules.map((rule, i) => (
          <RuleRow
            key={i}
            index={i}
            rule={rule}
            schemas={schemas}
            collections={collections}
            readOnly={readOnly}
            onChange={(r) => set(i, r)}
            onRemove={() =>
              onChange({ mayChange: rules.filter((_, j) => j !== i) })
            }
          />
        ))}
        {!readOnly && (
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="default"
              onClick={() =>
                onChange({
                  mayChange: [
                    ...rules,
                    firstKind
                      ? { kind: firstKind, can: ['update'] }
                      : { collection: collections[0]?.name, can: ['update'] },
                  ],
                })
              }
            >
              <Plus size={14} /> Add
            </Button>
            {wanted && wanted.length > 0 && (
              <Button
                size="sm"
                variant="default"
                onClick={() => onChange({ mayChange: wanted })}
              >
                Use what the test changed
              </Button>
            )}
          </div>
        )}
        <CheckRow
          compact
          checked={review}
          disabled={readOnly}
          onChange={(on) => onChange({ review: on })}
          title="Review before saving"
          description="A run's changes wait until someone approves them."
        />
      </section>
    </Card>
  )
}

function RuleRow({
  index,
  rule,
  schemas,
  collections,
  readOnly,
  onChange,
  onRemove,
}: {
  index: number
  rule: MayChangeRule
  schemas: Schema[]
  collections: Collection[]
  readOnly: boolean
  onChange: (rule: MayChangeRule) => void
  onRemove: () => void
}) {
  const where = rule.kind
    ? `kind:${rule.kind}`
    : `collection:${rule.collection}`
  const schema = rule.kind
    ? schemas.find((s) => s.name === rule.kind)
    : undefined
  const fields = schema ? fieldsWithInherited(schema, schemas, false) : []
  const limitsFields = rule.can.some((o) => FIELD_OPS.includes(o))
  const toggleOp = (op: ChangeOp, on: boolean) => {
    const can = on
      ? CHANGE_OPS.filter((o) => o === op || rule.can.includes(o))
      : rule.can.filter((o) => o !== op)
    onChange({ ...rule, can })
  }
  const toggleField = (name: string, on: boolean) => {
    const now = rule.fields ?? []
    onChange({
      ...rule,
      fields: on ? [...now, name] : now.filter((f) => f !== name),
    })
  }
  return (
    <div
      role="group"
      aria-label={`Rule ${index + 1}`}
      className="flex flex-col gap-2 rounded-md border border-border p-3"
    >
      <div className="flex items-center gap-2">
        <Select
          size="sm"
          aria-label="Records"
          value={where}
          disabled={readOnly}
          onChange={(e) => {
            const [type, name] = e.target.value.split(/:(.*)/s)
            const { kind: _k, collection: _c, fields: _f, ...rest } = rule
            onChange(
              type === 'kind'
                ? { ...rest, kind: name }
                : { ...rest, collection: name },
            )
          }}
        >
          {schemas.length > 0 && (
            <optgroup label="Kinds">
              {schemas.map((s) => (
                <option key={s.id} value={`kind:${s.name}`}>
                  {displayLabel(s.name, s.label)}
                </option>
              ))}
            </optgroup>
          )}
          {collections.length > 0 && (
            <optgroup label="Collections">
              {collections.map((c) => (
                <option key={c.id} value={`collection:${c.name}`}>
                  {c.name}
                </option>
              ))}
            </optgroup>
          )}
          {!schemas.some((s) => `kind:${s.name}` === where) &&
            !collections.some((c) => `collection:${c.name}` === where) && (
              <option value={where}>{rule.kind ?? rule.collection}</option>
            )}
        </Select>
        {!readOnly && (
          <IconButton
            icon={X}
            variant="danger"
            aria-label={`Remove rule ${index + 1}`}
            onClick={onRemove}
            className="ml-auto"
          />
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {CHANGE_OPS.map((op) => (
          <label key={op} className="flex items-center gap-1.5">
            <Checkbox
              checked={rule.can.includes(op)}
              disabled={readOnly}
              onChange={(e) => toggleOp(op, e.target.checked)}
            />
            {OP_LABEL[op]}
          </label>
        ))}
      </div>
      {limitsFields && (
        <div className="flex flex-col gap-1 text-sm">
          <label className="flex items-center gap-1.5">
            <Checkbox
              checked={rule.fields === undefined}
              disabled={readOnly}
              onChange={(e) =>
                onChange(
                  e.target.checked
                    ? (({ fields: _f, ...r }) => r)(rule)
                    : { ...rule, fields: [] },
                )
              }
            />
            All fields
          </label>
          {rule.fields !== undefined && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 pl-5">
              {fields.map((f) => (
                <label key={f.name} className="flex items-center gap-1.5">
                  <Checkbox
                    checked={rule.fields!.includes(f.name)}
                    disabled={readOnly}
                    onChange={(e) => toggleField(f.name, e.target.checked)}
                  />
                  {f.label}
                </label>
              ))}
              {fields.length === 0 &&
                rule.fields.map((name) => (
                  <label key={name} className="flex items-center gap-1.5">
                    <Checkbox
                      checked
                      disabled={readOnly}
                      onChange={() => toggleField(name, false)}
                    />
                    {name}
                  </label>
                ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
