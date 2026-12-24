export function MonoId({ id }: { id: string }) {
  return (
    <span className="font-mono text-xs text-fg-muted" title={id}>
      {id.slice(0, 8)}
    </span>
  )
}
