import { Link } from 'react-router'
import { usePins } from '../../hooks/usePins'
import { PinCount } from '../PinnedNav'
import type { NavTarget } from '../../utils/pins'

function AttentionCard({ pin }: { pin: NavTarget }) {
  return (
    <Link
      to={pin.to}
      className="group flex items-center justify-between gap-3 rounded-lg border border-border bg-canvas p-4 transition-colors hover:border-accent-subtle-border hover:bg-canvas-subtle"
    >
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold text-fg">{pin.label}</p>
        {pin.context && (
          <p className="truncate text-xs text-fg-muted">{pin.context}</p>
        )}
      </div>
      {/* PinCount renders nothing until the figure is known */}
      <span className="text-lg font-semibold tabular-nums text-fg">
        <PinCount target={pin} />
      </span>
    </Link>
  )
}

/** The top of Home once a filter is pinned: each with its live count under
 * "Needs your attention". Pinned collections and records live in the nav;
 * what was opened lately is in the command palette. */
export function HomeShortcuts() {
  const { pins } = usePins()
  const filters = pins.filter((p) => p.kind === 'view')
  if (filters.length === 0) return null
  return (
    <section aria-labelledby="home-attention">
      <h2 id="home-attention" className="mb-3 text-sm font-semibold text-fg">
        Needs your attention
      </h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {filters.map((pin) => (
          <AttentionCard key={pin.key} pin={pin} />
        ))}
      </div>
    </section>
  )
}
