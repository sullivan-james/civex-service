import { type ReactNode } from 'react'
import { errorMessage } from '../../lib/errors'
import { ArrowRight } from '../ui/icons'
import { Button, Card, EmptyState, ErrorState, InfoTip, Problem } from '../ui'

export interface WidgetCardProps {
  title: string
  description?: string
  /** Runs-view route to drill into for row-level detail, e.g.
   * `/runs?status=failed` -- widgets summarize, they don't duplicate rows. */
  viewRunsTo?: string
  viewRunsLabel?: string
  /** Where the content comes from: its error or its wait is shown instead. Once
   * it has answered, a failed refresh is said above what is there. */
  query?: { data?: unknown; error: unknown; isLoading: boolean }
  /** Said instead of the content when there is nothing to draw. */
  empty?: { title: string; message: string } | false
  /** Its height while loading: a chart's, unless it is shorter. */
  loadingHeight?: string
  children: ReactNode
}

/** Shared frame for a dashboard widget: title, optional drill-through link
 * to the Runs view, and a content slot. Every workflow-reliability widget
 * uses this so the grid reads as one dashboard rather than four
 * differently-styled cards. */
export function WidgetCard({
  title,
  description,
  viewRunsTo,
  viewRunsLabel = 'View runs',
  query,
  empty,
  loadingHeight = 'h-[240px]',
  children,
}: WidgetCardProps) {
  return (
    <Card
      title={
        <>
          {title}
          {description && <InfoTip>{description}</InfoTip>}
        </>
      }
      action={
        viewRunsTo && (
          <Button size="sm" variant="link" to={viewRunsTo}>
            {viewRunsLabel}
            <ArrowRight size={14} aria-hidden="true" />
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-3">
        {query?.data !== undefined && <Problem of={query.error} />}
        {query?.error && query.data === undefined ? (
          <ErrorState message={errorMessage(query.error)} />
        ) : query?.isLoading ? (
          <div
            className={`flex ${loadingHeight} items-center justify-center text-sm text-fg-muted`}
          >
            Loading…
          </div>
        ) : empty ? (
          <EmptyState {...empty} />
        ) : (
          children
        )}
      </div>
    </Card>
  )
}
