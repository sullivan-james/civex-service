import { useState } from 'react'
import { Button, Card, IconButton, Input, SegmentedControl } from '../../ui'
import { X } from '../../ui/icons'
import {
  cleanSite,
  type ComputerAccess,
  type DraftPermissions,
  type Network,
} from '../../../utils/workflowModel'

const h = 'text-xs font-semibold uppercase text-fg-subtle'

/** Permissions: whether changes wait to be approved, the internet, secrets
 * and, on computers, what it can reach. The workflow's Settings show each part
 * on a page of its own; this keeps them together where one page holds the
 * whole workflow. */
export function PermissionsSection({
  permissions,
  onComputers,
  onChange,
  readOnly = false,
}: {
  permissions: DraftPermissions
  /** It can run on computers. */
  onComputers: boolean
  onChange: (next: Partial<DraftPermissions>) => void
  readOnly?: boolean
}) {
  return (
    <Card title="Permissions">
      <div className="flex flex-col gap-4">
        <section aria-label="Saving" className="flex flex-col gap-2">
          <h3 className={h}>Saving</h3>
          <ReviewChoice
            permissions={permissions}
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

/** Whether what its Save steps change waits for someone to approve it. */
export function ReviewChoice({
  permissions,
  onChange,
  readOnly = false,
  scheduled = false,
}: {
  permissions: DraftPermissions
  /** It also starts on a schedule. */
  scheduled?: boolean
  onChange: (next: Partial<DraftPermissions>) => void
  readOnly?: boolean
}) {
  return (
    <div className="flex flex-col gap-1">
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
          ? 'What its Save steps change is held until someone approves it.'
          : 'What its Save steps change is saved when a run ends.'}
        {permissions.review &&
          scheduled &&
          ' Runs on its schedule save straight away: nobody is there to approve them.'}
      </p>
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
