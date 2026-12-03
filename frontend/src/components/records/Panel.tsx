import type { ReactNode } from 'react'
import { ChevronLeft, ChevronRight } from '../ui/icons'
import { Button, IconButton } from '../ui'

/** One panel of a record page: a title with Hide and move buttons over its
 * content. Hidden, it is one line with Show. */
export function Panel({
  title,
  hidden,
  onToggle,
  onMove,
  canMoveEarlier,
  canMoveLater,
  className = '',
  bodyClassName = '',
  children,
}: {
  title: string
  hidden: boolean
  onToggle: () => void
  onMove: (by: -1 | 1) => void
  canMoveEarlier: boolean
  canMoveLater: boolean
  className?: string
  bodyClassName?: string
  children: ReactNode
}) {
  if (hidden)
    return (
      <section
        aria-label={title}
        className={`flex items-center justify-between rounded-lg border border-dashed border-border bg-canvas px-3 py-2 text-sm text-fg-muted ${className}`}
      >
        <span>{title}</span>
        <Button size="sm" variant="link" onClick={onToggle}>
          Show
        </Button>
      </section>
    )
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
export const DEFAULT_PANELS: { order: PanelId[]; hidden: PanelId[] } = {
  order: ['fields', 'charts', 'list'],
  hidden: [],
}

/** The saved layout made whole: every panel once, in order. */
export function normalPanels(saved: { order?: string[]; hidden?: string[] }): {
  order: PanelId[]
  hidden: PanelId[]
} {
  const known = DEFAULT_PANELS.order
  const order = [
    ...(saved.order ?? []).filter((p): p is PanelId =>
      known.includes(p as PanelId),
    ),
  ]
  for (const p of known) if (!order.includes(p)) order.push(p)
  return {
    order: [...new Set(order)],
    hidden: (saved.hidden ?? []).filter((p): p is PanelId =>
      known.includes(p as PanelId),
    ),
  }
}

/** Panels in rows: the list is a row of its own, the rest share one while
 * they sit together. */
export function panelRows(order: PanelId[]): PanelId[][] {
  const rows: PanelId[][] = []
  for (const p of order) {
    const last = rows[rows.length - 1]
    if (p !== 'list' && last && last[0] !== 'list') last.push(p)
    else rows.push([p])
  }
  return rows
}
