import { useState } from 'react'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Button,
  Card,
  Chip,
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
  add: 'Add new records',
  update: 'Edit existing records',
  delete: 'Delete records',
  add_files: 'Attach files',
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
  scheduled = false,
}: {
  permissions: DraftPermissions
  schemas: Schema[]
  collections: Collection[]
  builtinsOnly: boolean
  /** It also starts on a schedule. */
  scheduled?: boolean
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
    <div className="flex flex-col gap-3">
      {rules.length === 0 && (
        <p className="text-sm text-fg-muted">
          {builtinsOnly
            ? 'It only changes what its steps say, so it needs no rules here.'
            : 'It can’t change any records yet. Add a rule to let it.'}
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
            <Plus size={14} /> Add a rule
          </Button>
        </div>
      )}
      <div className="flex flex-col gap-1">
        <Subheading as="h3">When it has changes to save</Subheading>
        <SegmentedControl<'now' | 'ask'>
          size="sm"
          label="Saving changes"
          value={permissions.review ? 'ask' : 'now'}
          options={[
            { value: 'now', label: 'Save straight away' },
            { value: 'ask', label: 'Wait for approval' },
          ]}
          onChange={(v) => !readOnly && onChange({ review: v === 'ask' })}
        />
        <p className="text-xs text-fg-muted">
          {permissions.review
            ? 'Its changes are held until someone looks them over and approves them.'
            : 'Its changes are saved as soon as a run makes them.'}
          {permissions.review &&
            scheduled &&
            ' Runs on its schedule save straight away: nobody is there to approve them.'}
        </p>
      </div>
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

/** What it reaches on the internet, in setup and in its steps: none, only
 * these sites, or any. */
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
  // One choice for setting up and for running: package sites are always open
  // while setting up; the sites chosen here are open in both.
  const choose = (r: StepsReach) => {
    setChoosing(r === 'sites')
    if (r === 'sites')
      set({ steps: sites.length ? sites : 'none', setup: sites })
    else set({ steps: r, setup: [] })
  }
  const options: { value: StepsReach; title: string; text: string }[] = [
    {
      value: 'none',
      title: 'Package sites only',
      text: 'Setup and steps reach only the sites that package managers use.',
    },
    {
      value: 'sites',
      title: 'Package sites and these sites',
      text: 'Also the sites you list, such as an API it calls.',
    },
    {
      value: 'any',
      title: 'Any site',
      text: 'Anything on the public internet.',
    },
  ]
  return (
    <div className="flex flex-col gap-3">
      <div
        role="radiogroup"
        aria-label="Internet"
        className="grid grid-cols-1 gap-2 sm:grid-cols-3"
      >
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={reach === o.value}
            aria-label={o.value === 'sites' ? 'Only these sites' : o.title}
            disabled={readOnly}
            onClick={() => choose(o.value)}
            className={`flex flex-col gap-1 rounded-md border p-3 text-left text-sm ${reach === o.value ? 'border-accent bg-accent-subtle' : 'border-border hover:bg-canvas-subtle'}`}
          >
            <span className="font-semibold">{o.title}</span>
            <span className="text-xs text-fg-muted">{o.text}</span>
          </button>
        ))}
      </div>
      {reach === 'sites' && (
        <SiteList
          label="Sites it may reach"
          sites={sites}
          readOnly={readOnly}
          onChange={(list) =>
            set({ steps: list.length ? list : 'none', setup: list })
          }
        />
      )}
      <p className="text-xs text-fg-muted">
        Always allowed, whichever you choose: package sites such as PyPI and
        CRAN. Setting up and running steps share this.
        {onComputers &&
          reach === 'sites' &&
          ' On a computer, steps get no internet unless this is Any site.'}
      </p>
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
  const summary = (() => {
    if (rule.can.length === 0) return 'It can’t change anything here.'
    const what = rule.can.map((o) => OP_LABEL[o].toLowerCase()).join(', ')
    const scope =
      limitsFields && rule.fields !== undefined
        ? rule.fields.length === 0
          ? ' (no fields chosen yet)'
          : ` (only ${rule.fields.join(', ')})`
        : ''
    return `It may ${what}${scope}.`
  })()
  return (
    <div
      role="group"
      aria-label={`Rule ${index + 1}`}
      className="flex flex-col gap-3 rounded-md border border-border p-3"
    >
      <div className="flex items-center gap-2">
        <span className="text-sm text-fg-muted">For</span>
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
      <div className="flex flex-col gap-1">
        <Subheading as="h4">It may</Subheading>
        <div
          role="group"
          aria-label="What it may do"
          className="flex flex-wrap gap-2"
        >
          {CHANGE_OPS.map((op) => (
            <Chip
              key={op}
              selected={rule.can.includes(op)}
              disabled={readOnly}
              onClick={() => toggleOp(op, !rule.can.includes(op))}
            >
              {OP_LABEL[op]}
            </Chip>
          ))}
        </div>
      </div>
      {limitsFields && (
        <div className="flex flex-col gap-1">
          <Subheading as="h4">Which fields it may change</Subheading>
          <SegmentedControl<'all' | 'some'>
            size="sm"
            label="Fields"
            value={rule.fields === undefined ? 'all' : 'some'}
            options={[
              { value: 'all', label: 'Any field' },
              { value: 'some', label: 'Only some fields' },
            ]}
            onChange={(v) =>
              !readOnly &&
              onChange(
                v === 'all'
                  ? (({ fields: _f, ...r }) => r)(rule)
                  : { ...rule, fields: rule.fields ?? [] },
              )
            }
          />
          {rule.fields !== undefined && (
            <div
              role="group"
              aria-label="Fields it may change"
              className="flex flex-wrap gap-2"
            >
              {(fields.length > 0
                ? fields.map((f) => ({ name: f.name, label: f.label }))
                : rule.fields.map((n) => ({ name: n, label: n }))
              ).map((f) => (
                <Chip
                  key={f.name}
                  selected={rule.fields!.includes(f.name)}
                  disabled={readOnly}
                  onClick={() =>
                    toggleField(f.name, !rule.fields!.includes(f.name))
                  }
                >
                  {f.label}
                </Chip>
              ))}
            </div>
          )}
        </div>
      )}
      <p className="text-xs text-fg-muted">{summary}</p>
    </div>
  )
}
