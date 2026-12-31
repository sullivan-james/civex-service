import type { ReactNode } from 'react'
import { describeSyncProgress } from '../../utils/syncProgress'
import { Card, ProgressBar, Spinner } from '../ui'

/** How far a copy from or to the server has got. */
export function SyncProgressCard({
  progress,
  children,
}: {
  progress: Parameters<typeof describeSyncProgress>[0]
  children?: ReactNode
}) {
  const text = describeSyncProgress(progress)
  return (
    <Card title={text.title}>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {text.fraction != null ? (
          <ProgressBar
            fraction={text.fraction}
            label={text.title}
            className="w-64 max-w-full"
          />
        ) : (
          <Spinner />
        )}
        <span className="text-fg-muted">{text.detail}</span>
      </div>
      {children}
    </Card>
  )
}
