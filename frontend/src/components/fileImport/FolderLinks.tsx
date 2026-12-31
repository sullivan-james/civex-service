import { useState } from 'react'
import { type Link } from '../../api/fileImports'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import { Button, Chip } from '../ui'
import { type Plan } from './plan'

/** Names asked about at once. */
const ASKED = 10

/** Which records names stand for: those with one called exactly that are said
 * already; the rest are asked once, and remembered with the import. */
export function Links({
  field,
  label,
  kind,
  names,
  found,
  plan,
  onPlan,
}: {
  field: string
  label: string
  kind: string
  names: string[]
  found: Record<string, Link | null>
  plan: Plan
  onPlan: (next: Plan) => void
}) {
  const [shown, setShown] = useState(ASKED)
  const said = plan.links?.[field] ?? {}
  const asked = names.filter((n) => said[n] || !found[n])
  const open = asked.filter((n) => !said[n])
  const set = (some: string[], link: Link | null) => {
    const next = { ...said }
    for (const n of some)
      if (link) next[n] = link
      else delete next[n]
    onPlan({ ...plan, links: { ...plan.links, [field]: next } })
  }
  if (!asked.length) return null
  return (
    <div className="mt-2 space-y-2">
      {asked.slice(0, shown).map((n) => (
        <div
          key={n}
          className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1fr)_18rem]"
        >
          <span className="min-w-0 break-words text-sm text-fg-muted">
            Which {label.toLowerCase()} is {n}?
          </span>
          {said[n] && !said[n].id ? (
            <span>
              <Chip
                onRemove={() => set([n], null)}
                removeLabel={`Choose again for ${n}`}
              >
                {said[n].new ? `New: ${n}` : 'Left empty'}
              </Chip>
            </span>
          ) : (
            <div className="space-y-1">
              <RecordSearchPicker
                schemaName={kind}
                aria-label={`${label} for ${n}`}
                placeholder="Search…"
                value={said[n]?.id}
                onChange={(id) => {
                  if (id !== said[n]?.id) set([n], id ? { id } : null)
                }}
              />
              {!said[n] && (
                <div className="flex gap-1">
                  <Button size="sm" onClick={() => set([n], { new: true })}>
                    Make it new
                  </Button>
                  <Button size="sm" onClick={() => set([n], {})}>
                    Leave empty
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      ))}
      {open.length > 1 && (
        <Button size="sm" onClick={() => set(open, { new: true })}>
          Make all {open.length.toLocaleString()} new
        </Button>
      )}
      {asked.length > shown && (
        <Button size="sm" variant="ghost" onClick={() => setShown(shown + 50)}>
          {(asked.length - shown).toLocaleString()} more names…
        </Button>
      )}
    </div>
  )
}
