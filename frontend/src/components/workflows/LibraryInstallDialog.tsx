import { useState } from 'react'
import type { InstallPlan, LibraryHere } from '../../api/remote'
import { useInstallPlan, useLibraryActions } from '../../hooks/useRemote'
import { FormDialog, CheckRow, Problem } from '../ui'
import { visibleText } from '../../utils/visibleText'

function stateOf(here: LibraryHere, had: number | null, to: number): string {
  if (here === 'same') return 'Unchanged'
  if (had) return had > to ? `Back from v${had}` : `Update from v${had}`
  if (here === 'different') return 'Replaces yours'
  return 'New'
}

/** Install a version of a library item (a workflow brings the plugin versions
 * it was published with). Shows what it writes, the commands and files it runs
 * and what starts it by itself, before anything is written. Commands and files
 * need an explicit "I trust this", for the version shown: that version is the
 * one installed, whatever is published meanwhile. */
export function LibraryInstallDialog({
  kind,
  name,
  version = null,
  onClose,
}: {
  kind: 'workflow' | 'plugin'
  name: string
  /** Which version; the newest when null. */
  version?: number | null
  onClose: () => void
}) {
  const [replace, setReplace] = useState(false)
  const force = false
  const options = { version, replace, force }
  const {
    data: plan,
    error,
    isPlaceholderData: asking,
  } = useInstallPlan({ kind, name }, options)
  const { install } = useLibraryActions()
  const [done, setDone] = useState<InstallPlan | null>(null)
  const changedHere = plan?.steps.some(
    (s) => s.here === 'different' && !s.local_version,
  )
  const top = plan?.steps[plan.steps.length - 1]
  const files = plan?.files ?? []
  const commands = plan?.commands ?? []
  const runsCode = files.length > 0 || commands.length > 0
  // What was trusted: another version, or other files, is asked about again.
  const shown = JSON.stringify([
    top?.item.version,
    top?.item.sha256,
    files.map((f) => f.sha256),
  ])
  const [trusted, setTrusted] = useState<string | null>(null)
  const title = `${version ? 'Install' : 'Install the newest'} ${
    top?.item.filename ?? name
  }${top ? ` (v${top.item.version})` : ''}`

  return (
    <FormDialog
      title={title}
      size="xl"
      onClose={onClose}
      busy={install.isPending}
      className="space-y-4 text-sm"
      cancel={done ? 'Close' : 'Cancel'}
      action={
        !done && {
          label: install.isPending ? 'Installing…' : 'Install',
          disabled:
            !plan ||
            asking ||
            (runsCode && trusted !== shown) ||
            plan.blocked.length > 0 ||
            plan.steps.every((s) => s.here === 'same') ||
            install.isPending,
          onClick: () =>
            install.mutate(
              {
                kind,
                name,
                version: top?.item.version ?? version,
                replace,
                force,
              },
              { onSuccess: setDone },
            ),
        }
      }
    >
      <Problem of={error} className="" />
      {!plan && !error && <p className="text-fg-muted">Checking…</p>}
      {plan && (
        <>
          <ul className="space-y-2">
            {plan.steps.map((s) => (
              <li key={s.path} className="rounded border border-border p-2">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-mono [overflow-wrap:anywhere]">
                    {s.path}
                  </span>
                  <span className="text-xs text-fg-muted">
                    {stateOf(s.here, s.local_version, s.item.version)} · v
                    {s.item.version}
                    {s.item.published_by
                      ? ` by ${s.item.published_by}`
                      : ''} ·{' '}
                    <span className="font-mono">
                      {s.item.sha256.slice(0, 12)}
                    </span>
                  </span>
                </div>
              </li>
            ))}
          </ul>
          {plan.warnings.length > 0 && (
            <ul className="space-y-1 text-attention">
              {plan.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
          {plan.blocked.length > 0 && (
            <ul role="alert" className="space-y-1 text-danger">
              {plan.blocked.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          )}
          {commands.length > 0 && (
            <section aria-label="Commands it runs">
              <h3 className="mb-1 font-medium">
                Commands it runs on this computer
              </h3>
              <ul className="max-h-60 space-y-1 overflow-y-auto">
                {commands.map((c, i) => (
                  <li key={i}>
                    <pre className="rounded bg-canvas-inset p-2 font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">
                      {visibleText(c)}
                    </pre>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {files.length > 0 && (
            <section aria-label="Files it brings">
              <h3 className="mb-1 font-medium">Files it brings</h3>
              <ul className="max-h-60 divide-y divide-border overflow-y-auto rounded border border-border">
                {files.map((f) => (
                  <li
                    key={f.path}
                    className="flex flex-wrap items-baseline justify-between gap-2 p-2"
                  >
                    <span className="font-mono [overflow-wrap:anywhere]">
                      {visibleText(f.path)}
                    </span>
                    <span className="text-xs text-fg-muted">
                      {f.keep
                        ? 'Yours stays'
                        : f.here === 'same'
                          ? 'Unchanged'
                          : f.here === 'absent'
                            ? 'New'
                            : 'Replaces yours'}{' '}
                      · v{f.version}
                      {f.published_by ? ` by ${f.published_by}` : ''} ·{' '}
                      <span className="font-mono">{f.sha256.slice(0, 12)}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {(changedHere || replace || files.some((f) => f.keep)) && !done && (
            <CheckRow
              compact
              title="Replace the files that were changed here"
              checked={replace}
              onChange={setReplace}
            />
          )}
          {runsCode && !done && (
            <CheckRow
              title="I trust this, and whoever published it"
              description="Its commands and files run on this computer."
              checked={trusted === shown}
              onChange={(on) => setTrusted(on ? shown : null)}
            />
          )}
          {done && (
            <p role="status" className="text-success">
              Installed.
            </p>
          )}
          <Problem of={install.error} className="" />
        </>
      )}
    </FormDialog>
  )
}
