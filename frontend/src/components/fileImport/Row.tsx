export function Rows({ children }: { children: React.ReactNode }) {
  return (
    <div className="divide-y divide-border rounded-md border border-border">
      {children}
    </div>
  )
}

export function Row({
  tick,
  name,
  title,
  about,
  says,
  below,
  children,
}: {
  tick?: React.ReactNode
  name: React.ReactNode
  title?: string
  about: string
  says: React.ReactNode
  below?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className="px-3 py-2">
      <div className="grid min-h-10 items-center gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0 text-sm">
          <div className="break-words" title={title}>
            {tick && <span className="mr-2 inline-block">{tick}</span>}
            <span className="font-medium text-fg">{name}</span>{' '}
            <span className="text-fg-muted">{about}</span>
          </div>
          {says}
        </div>
        {children}
      </div>
      {below}
    </div>
  )
}
