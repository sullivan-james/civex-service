import { AuditValue } from '../audit/AuditValue'
import { Button } from '../ui'

/** Under a field whose save was refused because someone else changed it
 * while it was being edited: both values, and the choice between them. */
export function EditClash({
  dtype,
  theirs,
  yours,
  busy,
  onKeepTheirs,
  onUseYours,
}: {
  dtype?: string | null
  theirs: unknown
  yours: unknown
  busy?: boolean
  onKeepTheirs: () => void
  onUseYours: () => void
}) {
  return (
    <div
      role="alert"
      className="mt-1 space-y-2 rounded-md border border-attention-muted bg-attention-subtle px-3 py-2 font-sans text-sm"
    >
      <p className="font-medium text-attention">
        Someone else changed this while you were editing. Yours was not saved.
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        <dt className="text-fg-muted">Theirs</dt>
        <dd data-testid="clash-theirs">
          <AuditValue value={theirs} dtype={dtype} compact />
        </dd>
        <dt className="text-fg-muted">Yours</dt>
        <dd data-testid="clash-yours">
          <AuditValue value={yours} dtype={dtype} compact />
        </dd>
      </dl>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={onKeepTheirs} disabled={busy}>
          Keep theirs
        </Button>
        <Button
          size="sm"
          variant="primary"
          onClick={onUseYours}
          disabled={busy}
        >
          Use yours
        </Button>
      </div>
    </div>
  )
}
