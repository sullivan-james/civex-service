import type { ReactNode } from 'react'
import { ChevronLeft, ChevronRight } from '../ui/icons'
import { Button, IconButton } from '../ui'

/** One panel of a record page: a title with Hide and move buttons over its
 * content. Hidden, it is one line with Show. */
export function Panel({
  title,
  onToggle,
  onMove,
  canMoveEarlier,
  canMoveLater,
  className = '',
  bodyClassName = '',
  children,
}: {
  title: string
  onToggle: () => void
  onMove: (by: -1 | 1) => void
  canMoveEarlier: boolean
  canMoveLater: boolean
  className?: string
  bodyClassName?: string
  children: ReactNode
}) {
  return (
    <section
      aria-label={title}
      className={`flex min-w-0 flex-col rounded-lg border border-border bg-canvas ${className}`}
    >
      <header className="flex items-center gap-1 border-b border-border-muted px-3 py-1.5">
        <h2 className="flex-1 text-xs font-semibold uppercase tracking-wide text-fg-muted">
          {title}
        </h2>
        <IconButton
          icon={ChevronLeft}
          size="sm"
          aria-label={`Move ${title} earlier`}
          disabled={!canMoveEarlier}
          onClick={() => onMove(-1)}
        />
        <IconButton
          icon={ChevronRight}
          size="sm"
          aria-label={`Move ${title} later`}
          disabled={!canMoveLater}
          onClick={() => onMove(1)}
        />
        <Button size="sm" variant="ghost" onClick={onToggle}>
          Hide
        </Button>
      </header>
      <div className={`min-w-0 flex-1 p-3 ${bodyClassName}`}>{children}</div>
    </section>
  )
}

export type PanelId = 'fields' | 'charts' | 'list'
/** What a record page opens with: the fields beside what is inside, the charts
 * folded away until asked for. */
export const DEFAULT_PANELS: { order: PanelId[]; hidden: PanelId[] } = {
  order: ['fields', 'list', 'charts'],
  hidden: ['charts'],
}

/** The saved layout made whole: every panel once, in order. */
export function normalPanels(saved: { order?: string[]; hidden?: string[] }): {
  order: PanelId[]
  hidden: PanelId[]
} {
  const known = DEFAULT_PANELS.order
  const fresh = saved.order === undefined && saved.hidden === undefined
  const order = [
    ...(saved.order ?? []).filter((p): p is PanelId =>
      known.includes(p as PanelId),
    ),
  ]
  for (const p of known) if (!order.includes(p)) order.push(p)
  return {
    order: [...new Set(order)],
    hidden: (fresh ? DEFAULT_PANELS.hidden : (saved.hidden ?? [])).filter(
      (p): p is PanelId => known.includes(p as PanelId),
    ),
  }
}

/** The shown panels in rows of at most two, in order. A hidden panel takes no
 * room: the ones left share the width. */
export function panelRows(order: PanelId[], hidden: PanelId[]): PanelId[][] {
  const shown = order.filter((p) => !hidden.includes(p))
  const rows: PanelId[][] = []
  for (let i = 0; i < shown.length; i += 2) rows.push(shown.slice(i, i + 2))
  return rows
}

/** The width of a panel in a row of two: the fields are a rail, what is
 * inside gets most of the rest. */
export const PANEL_WIDTH: Record<PanelId, string> = {
  fields: 'minmax(20rem,26rem)',
  list: 'minmax(0,2fr)',
  charts: 'minmax(0,1fr)',
}
