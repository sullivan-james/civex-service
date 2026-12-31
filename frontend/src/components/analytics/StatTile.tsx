export interface StatTileProps {
  label: string
  value: string | number
}

/** One number on a plain card: widgets that need a grid of these compose
 * their own layout. */
export function StatTile({ label, value }: StatTileProps) {
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-border bg-canvas p-4">
      <span className="text-xs font-medium text-fg-muted">{label}</span>
      <span className="text-2xl font-semibold text-fg">{value}</span>
    </div>
  )
}
