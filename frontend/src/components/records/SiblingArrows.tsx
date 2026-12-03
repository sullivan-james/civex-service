import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { ChevronLeft, ChevronRight } from '../ui/icons'

/** "2 of 5" with arrows to the records beside this one: the same kind under
 * the same parent. Nothing is shown when it is the only one. */
export function SiblingArrows({
  records,
  currentId,
  to,
}: {
  records: { id: string }[]
  currentId: string
  to: (id: string) => string
}) {
  const at = records.findIndex((r) => r.id === currentId)
  if (at < 0 || records.length < 2) return null
  const arrow = (id: string | undefined, label: string, icon: ReactNode) =>
    id ? (
      <Link
        to={to(id)}
        aria-label={label}
        className="inline-flex h-6 w-6 items-center justify-center rounded text-fg-muted hover:bg-canvas-subtle"
      >
        {icon}
      </Link>
    ) : (
      <span className="inline-flex h-6 w-6 items-center justify-center text-fg-subtle">
        {icon}
      </span>
    )
  return (
    <span className="mr-3 inline-flex items-center gap-0.5 align-middle">
      {arrow(records[at - 1]?.id, 'Previous', <ChevronLeft size={14} />)}
      <span className="px-1 text-xs tabular-nums">
        {at + 1} of {records.length}
      </span>
      {arrow(records[at + 1]?.id, 'Next', <ChevronRight size={14} />)}
    </span>
  )
}
