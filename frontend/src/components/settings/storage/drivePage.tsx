import type { ReactNode } from 'react'
import { Skeleton } from '../../ui'

/** Where a drive's page sits. */
export const crumbs = (name: string) => [
  { label: 'Settings', to: '/settings' },
  { label: 'Storage', to: '/settings/storage' },
  { label: name },
]

export function DriveLoading() {
  return (
    <div className="space-y-3" aria-hidden="true">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-40 w-full" />
    </div>
  )
}

/** A drive's name with how it is beside it. */
export function DriveTitle({
  name,
  status,
  children,
}: {
  name: string
  status: ReactNode
  children?: ReactNode
}) {
  return (
    <span className="flex flex-wrap items-center gap-3">
      {name}
      <span className="text-sm font-normal">{status}</span>
      {children}
    </span>
  )
}
