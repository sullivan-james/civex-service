import { Button } from '../ui'
import { useState } from 'react'
import type { ResolvedEntry, ToolCallEntry } from '../../types/ai'
import { applyProposal, isBulkable, parseResult } from './proposals'

// Appears above the stacked cards when 2+ proposals from the same turn can
// be applied together (e.g. several records proposed at once). Destructive
// and save_* proposals are excluded and always need an individual click, so
// a single click can never approve something the user hasn't seen.
export default function BulkApprovalBar({
  entries,
  onResolve,
  locked = false,
  onApplying,
}: {
  entries: ToolCallEntry[]
  onResolve: (resolutions: ResolvedEntry[]) => void
  /** One of the approvals is being applied on its own: this waits. */
  locked?: boolean
  /** Told when the batch starts and stops being applied. */
  onApplying?: (on: boolean) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const bulkable = entries.filter(isBulkable)

  if (bulkable.length < 2) return null

  async function approveAll() {
    setBusy(true)
    onApplying?.(true)
    setError('')
    // Collect every resolution locally and resolve them in one combined call
    // at the end (rather than once per item) -- so the chat only auto-continues
    // once for the whole batch, not once per approved item.
    const resolutions: ResolvedEntry[] = []
    for (const entry of bulkable) {
      try {
        const result = await applyProposal(entry)
        resolutions.push({ id: entry.id, ...result })
      } catch (e) {
        const label = parseResult(entry.result)?.summary ?? entry.name
        setError(
          `Stopped at "${label}": ${e instanceof Error ? e.message : String(e)}`,
        )
        break
      }
    }
    if (resolutions.length > 0) onResolve(resolutions)
    setBusy(false)
    onApplying?.(false)
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-canvas px-3 py-2 text-xs">
      <span className="text-fg-muted">
        {bulkable.length} changes from this turn can be approved together
      </span>
      <div className="flex flex-wrap items-center gap-2">
        {error && (
          <span role="alert" className="text-danger">
            {error}
          </span>
        )}
        <Button
          variant="primary"
          onClick={approveAll}
          disabled={busy || locked}
        >
          {busy ? 'Approving…' : `Approve all ${bulkable.length}`}
        </Button>
      </div>
    </div>
  )
}
