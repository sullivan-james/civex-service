import { useState } from 'react'
import type { ResolvedEntry, ToolCallEntry } from '../../types/ai'
import { applyProposal, isSaveToolName, parseResult } from './proposals'
import { Button, Field, Input } from '../ui'
import { AlertTriangle } from '../ui/icons'

// Pinned above the input while a proposal awaits the user.
//
// Rendered with `key={entry.id}` by the caller so each proposal gets a fresh
// component instance — otherwise React reuses the same instance across
// different proposals (same position in the tree) and stale `busy`/`stem`/
// `error` state bleeds from one approval into the next.
export default function ApprovalBar({
  entry,
  onResolve,
  locked = false,
  onApplying,
}: {
  entry: ToolCallEntry
  onResolve: (resolutions: ResolvedEntry[]) => void
  /** Another approval is being applied: this one waits. */
  locked?: boolean
  /** Told when this one starts and stops being applied. */
  onApplying?: (on: boolean) => void
}) {
  const parsed = parseResult(entry.result)
  const isSaveTool = isSaveToolName(entry.name)
  const destructive = Boolean(parsed?.destructive)
  const safeInput = entry.input ?? {}
  const [stem, setStem] = useState(
    (safeInput.stem ?? safeInput.name ?? '') as string,
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function approve() {
    setBusy(true)
    onApplying?.(true)
    setError('')
    try {
      const result = await applyProposal(entry, stem)
      onResolve([{ id: entry.id, ...result }])
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
      onApplying?.(false)
    }
  }

  const summary = isSaveTool
    ? 'Save this workflow?'
    : ((parsed?.summary as string) ?? 'Apply this change?')
  const approveLabel = destructive ? 'Delete' : isSaveTool ? 'Save' : 'Approve'

  return (
    <div
      className={`rounded-md border p-3 ${destructive ? 'bg-danger-subtle border-danger-muted' : 'bg-accent-subtle border-accent-muted'}`}
    >
      <div
        className={`flex items-center gap-1 text-xs font-semibold mb-1 ${destructive ? 'text-danger' : 'text-accent'}`}
      >
        {destructive ? (
          <>
            <AlertTriangle size={12} /> Destructive action — needs your approval
          </>
        ) : (
          'Needs your approval'
        )}
      </div>
      <div className="text-sm text-fg mb-2">{summary}</div>
      {isSaveTool && (
        <div className="flex items-center gap-2 mb-2">
          <Field label="Filename" hideLabel className="flex-1">
            <Input
              value={stem}
              onValue={setStem}
              placeholder="filename-stem"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              size="sm"
            />
          </Field>
          <span className="text-fg-subtle text-xs">
            {entry.name === 'save_workflow' ? '.yaml' : '.py'}
          </span>
        </div>
      )}
      {error && (
        <div role="alert" className="mb-2 text-xs text-danger">
          {error}
        </div>
      )}
      <div className="flex gap-2">
        <Button
          variant={destructive ? 'danger' : 'primary'}
          onClick={approve}
          disabled={busy || locked || (isSaveTool && !stem.trim())}
        >
          {busy ? 'Working…' : approveLabel}
        </Button>
        <Button
          onClick={() => onResolve([{ id: entry.id, outcome: 'cancelled' }])}
          disabled={busy || locked}
        >
          Cancel
        </Button>
      </div>
    </div>
  )
}
