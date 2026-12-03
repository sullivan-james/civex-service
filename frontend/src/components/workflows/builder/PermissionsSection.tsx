import { useState } from 'react'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Button,
  Card,
  CheckRow,
  Checkbox,
  IconButton,
  Input,
  SegmentedControl,
  Select,
  Subheading,
} from '../../ui'
import { Plus, X } from '../../ui/icons'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import {
  CHANGE_OPS,
  cleanSite,
  type ChangeOp,
  type ComputerAccess,
  type DataRule,
  type DraftPermissions,
  type Network,
} from '../../../utils/workflowModel'
import type { PermissionGap } from '../../../utils/permissionGaps'
import { stepName } from '../../../utils/workflowFlow'

const OP_LABEL: Record<ChangeOp, string> = {
  add: 'Add',
  update: 'Edit',
  delete: 'Delete',
  add_files: 'Add files',
  remove_files: 'Remove files',
}
/** The operations a field list limits. */
const FIELD_OPS: ChangeOp[] = ['update', 'add_files', 'remove_files']

const h = 'text-xs font-semibold uppercase text-fg-subtle'

/** Permissions: what its runs may change (Data), whether changes wait to be
 * approved, the internet, secrets and, on computers, what it can reach. The
 * workflow's Settings show each part on a page of its own; this keeps them
 * together where one page holds the whole workflow. */
export function PermissionsSection({
  permissions,
  schemas,
  collections,
  builtinsOnly,
  onComputers,
  gaps = [],
  onAllow,
  onChange,
  readOnly = false,
}: {
  permissions: DraftPermissions
  schemas: Schema[]
  collections: Collection[]
  /** No step runs a command: built-in steps save what they say. */
  builtinsOnly: boolean
  /** It can run on computers. */
  onComputers: boolean
  /** What the last test changed that this doesn't allow. */
  gaps?: PermissionGap[]
  onAllow?: (gap: PermissionGap) => void
  onChange: (next: Partial<DraftPermissions>) => void
  readOnly?: boolean
}) {
  return (
    <Card title="Permissions">
      <div className="flex flex-col gap-4">
        <section aria-label="Data" className="flex flex-col gap-2">
          <h3 className={h}>Data</h3>
          <DataAccess
            permissions={permissions}
            schemas={schemas}
            collections={collections}
            builtinsOnly={builtinsOnly}
            gaps={gaps}
            onAllow={onAllow}
            onChange={onChange}
            readOnly={readOnly}
          />
        </section>
        <section aria-label="Internet" className="flex flex-col gap-2">
          <h3 className={h}>Internet</h3>
          <InternetChoice
            permissions={permissions}
            onChange={onChange}
            readOnly={readOnly}
          />
        </section>
        <section aria-label="Secrets" className="flex flex-col gap-2">
          <h3 className={h}>Secrets</h3>
          <Secrets
            names={permissions.secrets}
            readOnly={readOnly}
            onChange={(secrets) => onChange({ secrets })}
          />
        </section>
        {onComputers && (
          <section aria-label="This computer" className="flex flex-col gap-2">
            <h3 className={h}>This computer</h3>
            <ComputerChoice
              permissions={permissions}
              onChange={onChange}
              readOnly={readOnly}
            />
          </section>
        )}
      </div>
    </Card>
  )
}

/** What its runs may change, record by record, and whether a change waits
 * for someone to approve it. */
export function DataAccess({
  permissions,
  schemas,
  collections,
  builtinsOnly,
  gaps = [],
  onAllow,
  onChange,
  readOnly = false,
}: {
  permissions: DraftPermissions
  schemas: Schema[]
  collections: Collection[]
  builtinsOnly: boolean
  gaps?: PermissionGap[]
  onAllow?: (gap: PermissionGap) => void
  onChange: (next: Partial<DraftPermissions>) => void
  readOnly?: boolean
}) {
  const rules = permissions.data
  const set = (i: number, rule: DataRule) =>
    onChange({ data: rules.map((r, j) => (j === i ? rule : r)) })
  const firstKind = schemas[0]?.name
  return (
    <div className="flex flex-col gap-2">
      {rules.length === 0 && (
        <p className="text-sm text-fg-muted">
          {builtinsOnly ? 'Changes what its steps say' : 'Can’t change data'}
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
          onRemove={() => onChange({ data: rules.filter((_, j) => j !== i) })}
        />
      ))}
      {gaps.map((g, i) => (
        <p
          key={i}
          className="flex flex-wrap items-center gap-x-2 text-sm [overflow-wrap:anywhere]"
        >
          <span>
            {g.step ? stepName(g.step) : 'It'} changes{' '}
            {g.fields.length > 0
              ? `${g.fields.length} field${g.fields.length === 1 ? '' : 's'}`
              : `${g.kind ?? g.collection} records`}{' '}
            this workflow can’t change
          </span>
          {!readOnly && onAllow && (
            <Button size="sm" variant="link" onClick={() => onAllow(g)}>
              Allow
            </Button>
          )}
        </p>
      ))}
      {!readOnly && (
        <div>
          <Button
            size="sm"
            variant="default"
            onClick={() =>
              onChange({
                data: [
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
        </div>
      )}
      <CheckRow
        compact
        checked={permissions.review}
        disabled={readOnly}
        onChange={(on) => onChange({ review: on })}
        title="Ask before saving"
      />
    </div>
  )
}

/** Sites, added one at a time: a list of names, each removable. */
export function SiteList({
  sites,
  label,
  onChange,
  readOnly = false,
}: {
  sites: string[]
  label: string
  onChange: (sites: string[]) => void
  readOnly?: boolean
}) {
  const [typed, setTyped] = useState('')
  const [bad, setBad] = useState(false)
  const add = () => {
    const site = cleanSite(typed)
    if (!site) return setBad(true)
    if (!sites.includes(site)) onChange([...sites, site])
    setTyped('')
    setBad(false)
  }
  return (
    <div className="flex flex-col gap-2">
      {sites.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={label}>
          {sites.map((site) => (
            <li
              key={site}
              className="flex items-center gap-1 rounded border border-border px-2 py-0.5 font-mono text-xs"
            >
              {site}
              {!readOnly && (
                <IconButton
                  icon={X}
                  size="sm"
                  aria-label={`Remove ${site}`}
                  onClick={() => onChange(sites.filter((x) => x !== site))}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            add()
          }}
        >
          <Input
            size="sm"
            aria-label={`Add a site: ${label}`}
            className="w-64 font-mono"
            placeholder="example.com"
            value={typed}
            onChange={(e) => {
              setTyped(e.target.value)
              setBad(false)
            }}
          />
          <Button size="sm" type="submit" disabled={!typed.trim()}>
            Add
          </Button>
          {bad && (
            <span className="text-sm text-danger">
              A site's name only, like example.com or *.example.com
            </span>
          )}
        </form>
      )}
    </div>
  )
}

type StepsReach = 'none' | 'sites' | 'any'

/** What it reaches on the internet: while setting up (package sites always,
 * plus these) and while its steps run (none, these sites, or any). */
export function InternetChoice({
  permissions,
  onChange,
  onComputers = false,
  readOnly = false,
}: {
  permissions: DraftPermissions
  onChange: (next: Partial<DraftPermissions>) => void
  /** It also runs on computers, where only "any site" gives steps internet. */
  onComputers?: boolean
  readOnly?: boolean
}) {
  const net = permissions.network
  const set = (next: Partial<Network>) =>
    !readOnly && onChange({ network: { ...net, ...next } })
  // "Only these sites" with none added yet writes nothing, so it is held here.
  const [choosing, setChoosing] = useState(false)
  const reach: StepsReach = Array.isArray(net.steps)
    ? 'sites'
    : choosing && net.steps === 'none'
      ? 'sites'
      : net.steps
  const sites = Array.isArray(net.steps) ? net.steps : []
  return (
    <div className="flex flex-col gap-5">
      <section className="flex flex-col gap-2">
        <Subheading as="h3">While setting up</Subheading>
        <p className="text-sm text-fg-muted">
          Package sites are always allowed. Add any other site setup needs.
        </p>
        <SiteList
          label="Sites while setting up"
          sites={net.setup}
          readOnly={readOnly}
          onChange={(setup) => set({ setup })}
        />
      </section>
      <section className="flex flex-col gap-2">
        <Subheading as="h3">While steps run</Subheading>
        <SegmentedControl<StepsReach>
          size="sm"
          label="While steps run"
          value={reach}
          options={[
            { value: 'none', label: 'No internet' },
            { value: 'sites', label: 'Only these sites' },
            { value: 'any', label: 'Any site' },
          ]}
          onChange={(r) => {
            setChoosing(r === 'sites')
            set({ steps: r === 'sites' ? (sites.length ? sites : 'none') : r })
          }}
        />
        {reach === 'sites' && (
          <SiteList
            label="Sites while steps run"
            sites={sites}
            readOnly={readOnly}
            onChange={(steps) => set({ steps: steps.length ? steps : 'none' })}
          />
        )}
        {onComputers && reach === 'sites' && (
          <p className="text-sm text-fg-muted">
            On a computer, steps get no internet unless this is Any site.
          </p>
        )}
      </section>
    </div>
  )
}

/** On a computer: what of it the steps reach. */
export function ComputerChoice({
  permissions,
  onChange,
  readOnly = false,
}: {
  permissions: DraftPermissions
  onChange: (next: Partial<DraftPermissions>) => void
  readOnly?: boolean
}) {
  return (
    <div className="flex flex-col gap-2">
      <SegmentedControl<ComputerAccess>
        size="sm"
        label="This computer"
        value={permissions.computer}
        options={[
          { value: 'own_folder', label: 'Only its own folder' },
          { value: 'everything', label: 'Everything' },
        ]}
        onChange={(computer) => !readOnly && onChange({ computer })}
      />
      <p className="text-xs text-fg-muted">On Windows: always Everything</p>
    </div>
  )
}

/** The secrets its steps get, by name. */
export function Secrets({
  names,
  readOnly,
  onChange,
}: {
  names: string[]
  readOnly: boolean
  onChange: (names: string[]) => void
}) {
  const [typed, setTyped] = useState('')
  const name = typed
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9_]/g, '_')
  const add = () => {
    if (name && !names.includes(name)) onChange([...names, name])
    setTyped('')
  }
  return (
    <div className="flex flex-col gap-2">
      {names.length === 0 && readOnly && (
        <p className="text-sm text-fg-muted">None</p>
      )}
      {names.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {names.map((n) => (
            <li
              key={n}
              className="flex items-center gap-1 rounded border border-border px-2 py-0.5 font-mono text-xs"
            >
              {n}
              {!readOnly && (
                <IconButton
                  icon={X}
                  size="sm"
                  aria-label={`Remove ${n}`}
                  onClick={() => onChange(names.filter((x) => x !== n))}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            add()
          }}
        >
          <Input
            size="sm"
            aria-label="Secret name"
            className="w-48 font-mono"
            placeholder="API_KEY"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          <Button size="sm" type="submit" disabled={!name}>
            Add
          </Button>
        </form>
      )}
    </div>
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
  rule: DataRule
  schemas: Schema[]
  collections: Collection[]
  readOnly: boolean
  onChange: (rule: DataRule) => void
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
