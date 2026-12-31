import { useState, type KeyboardEvent } from 'react'
import { Button, IconButton, Input, Problem, SegmentedControl } from '../../ui'
import { X } from '../../ui/icons'
import {
  cleanSite,
  type ComputerAccess,
  type DraftPermissions,
  type Network,
} from '../../../utils/workflowModel'

/** Whether what its Save steps change waits for someone to approve it. */
export function ReviewChoice({
  permissions,
  onChange,
  scheduled = false,
}: {
  permissions: DraftPermissions
  /** It also starts on a schedule. */
  scheduled?: boolean
  onChange: (next: Partial<DraftPermissions>) => void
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
        onChange={(v) => onChange({ review: v === 'ask' })}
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
}: {
  sites: string[]
  label: string
  onChange: (sites: string[]) => void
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
              <IconButton
                icon={X}
                size="sm"
                aria-label={`Remove ${site}`}
                onClick={() => onChange(sites.filter((x) => x !== site))}
              />
            </li>
          ))}
        </ul>
      )}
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
          onValue={(v) => {
            setTyped(v)
            setBad(false)
          }}
        />
        <Button size="sm" type="submit" disabled={!typed.trim()}>
          Add
        </Button>
        <Problem
          of={bad && "A site's name only, like example.com or *.example.com"}
        />
      </form>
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
}: {
  permissions: DraftPermissions
  onChange: (next: Partial<DraftPermissions>) => void
  /** It also runs on computers, where only "any site" gives steps internet. */
  onComputers?: boolean
}) {
  const net = permissions.network
  const set = (next: Partial<Network>) =>
    onChange({ network: { ...net, ...next } })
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
  // One stop for Tab, and the arrow keys choose, as in any radio group.
  const byKey = (e: KeyboardEvent<HTMLButtonElement>, at: number) => {
    const step =
      e.key === 'ArrowRight' || e.key === 'ArrowDown'
        ? 1
        : e.key === 'ArrowLeft' || e.key === 'ArrowUp'
          ? -1
          : 0
    if (!step) return
    e.preventDefault()
    const next = (at + step + options.length) % options.length
    const radios =
      e.currentTarget.parentElement?.querySelectorAll<HTMLElement>(
        '[role="radio"]',
      )
    radios?.[next]?.focus()
    choose(options[next].value)
  }
  return (
    <div className="flex flex-col gap-3">
      <div
        role="radiogroup"
        aria-label="Internet"
        className="grid grid-cols-1 gap-2 sm:grid-cols-3"
      >
        {options.map((o, i) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={reach === o.value}
            aria-label={o.title}
            tabIndex={reach === o.value ? 0 : -1}
            onKeyDown={(e) => byKey(e, i)}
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
          onChange={(list) =>
            set({ steps: list.length ? list : 'none', setup: list })
          }
        />
      )}
      <p className="text-xs text-fg-muted">
        Always allowed, whichever you choose: package sites such as PyPI and
        CRAN. Setting up and running steps share this.
        {onComputers &&
          ' On a computer, this holds only for steps that run in an image with Docker; there they get no internet unless this is Any site.'}
      </p>
    </div>
  )
}

/** On a computer: what of it the steps reach. */
export function ComputerChoice({
  permissions,
  onChange,
}: {
  permissions: DraftPermissions
  onChange: (next: Partial<DraftPermissions>) => void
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
        onChange={(computer) => onChange({ computer })}
      />
      <p className="text-xs text-fg-muted">
        What the workflow says it needs. Civex does not hold it to this: only an
        image with Docker keeps steps to their own folder.
      </p>
    </div>
  )
}
