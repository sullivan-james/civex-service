import { useState, type ReactNode } from 'react'
import type { StepBuilt as Built } from '../../api/workflows'
import { Button } from '../ui'
import { formatTimestamp } from '../../utils/dates'
import { secs } from '../../utils/stepBuilt'

/** Packages shown before "+N more". */
const SHOWN_PACKAGES = 12

const shortDigest = (d: string) => (d.length > 19 ? `${d.slice(0, 19)}…` : d)

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[7rem_1fr] gap-x-3">
      <span className="text-fg-muted">{label}</span>
      <div className="min-w-0 [overflow-wrap:anywhere]">{children}</div>
    </li>
  )
}

/** How a step's environment was made, in the order it happened: the image,
 * the setup commands (or the earlier environment it reused), the packages,
 * the cache, the resources it had and used, and where it ran. Only what the
 * host said; a part it did not say is left out. `facts` (older hosts and this
 * machine: image and digest as text) are shown when there is no `built`. */
export default function StepBuilt({
  built,
  facts,
  onSetupLog,
}: {
  built?: Built | null
  facts?: Record<string, string>
  /** Show the part of the step's log a setup command printed. */
  onSetupLog?: (command: string) => void
}) {
  const [allPackages, setAllPackages] = useState(false)
  if (!built) {
    const rows = Object.entries(facts ?? {}).filter(([, v]) => v)
    if (rows.length === 0) return null
    return (
      <ol aria-label="Environment" className="flex flex-col gap-1">
        {rows.map(([k, v]) => (
          <Row key={k} label={k === 'where' ? 'Ran on' : k.replace('_', ' ')}>
            <span className="font-mono">{v}</span>
          </Row>
        ))}
      </ol>
    )
  }
  const b = built
  const packages = allPackages
    ? b.packages
    : b.packages.slice(0, SHOWN_PACKAGES)
  const hidden = b.packages.length - packages.length
  const resources = [
    b.cpu != null && `${b.cpu} CPU`,
    b.memory_mb != null && `${b.memory_mb.toLocaleString()} MB memory`,
    b.scratch_mb != null && `${b.scratch_mb.toLocaleString()} MB scratch`,
  ].filter(Boolean)
  // What it used, said only when the host measured something; a part it did
  // not measure is "not measured", never 0.
  const of = (limit: number | null | undefined) =>
    limit != null ? ` of ${limit.toLocaleString()}` : ''
  const mb = (n: number) => Math.round(n).toLocaleString()
  const scratch = b.scratch_peak_mb ?? b.scratch_used_mb
  const measured =
    b.peak_memory_mb != null || b.cpu_seconds != null || scratch != null
  const used = measured
    ? [
        `Memory ${
          b.peak_memory_mb != null
            ? `${mb(b.peak_memory_mb)} MB${of(b.memory_mb)}`
            : 'not measured'
        }`,
        `CPU ${
          b.cpu_seconds != null ? secs(b.cpu_seconds) || '0s' : 'not measured'
        }`,
        `Scratch ${
          scratch != null
            ? `${mb(scratch)} MB${of(b.scratch_mb)}`
            : 'not measured'
        }`,
      ]
    : []
  const cache =
    b.cache_restored == null && b.cache_saved == null
      ? null
      : [
          b.cache_restored
            ? 'restored'
            : b.cache_restored === false && 'none to restore',
          b.cache_saved ? 'saved' : null,
        ]
          .filter(Boolean)
          .join(', ')
  // How long getting ready took is on the step's Environment line.
  return (
    <div className="flex flex-col gap-2">
      <ol aria-label="Environment" className="flex flex-col gap-1.5">
        {b.image && (
          <Row label="Image">
            <span className="font-mono">{b.image}</span>
            {b.digest && (
              <span className="font-mono text-fg-muted" title={b.digest}>
                {' '}
                {shortDigest(b.digest)}
              </span>
            )}
            {b.image_pulled != null && (
              <span className="text-fg-muted">
                {' · '}
                {b.image_pulled ? 'pulled' : 'already there'}
                {b.image_pulled &&
                  secs(b.image_seconds) &&
                  ` in ${secs(b.image_seconds)}`}
              </span>
            )}
          </Row>
        )}
        {b.setup_reused_from ? (
          <Row label="Setup">
            Reused an environment prepared{' '}
            {formatTimestamp(b.setup_reused_from, { seconds: false })}
          </Row>
        ) : (
          b.setup.length > 0 && (
            <Row label="Setup">
              <ol className="flex flex-col gap-0.5">
                {b.setup.map((c, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="min-w-0 flex-1 font-mono">
                      {c.command}
                    </span>
                    <span className="shrink-0 text-fg-muted">
                      {secs(c.seconds)}
                      {c.exit_code != null && (
                        <span
                          className={c.exit_code === 0 ? '' : 'text-danger'}
                        >
                          {' '}
                          exit {c.exit_code}
                        </span>
                      )}
                    </span>
                    {onSetupLog && (
                      <Button
                        variant="link"
                        size="sm"
                        onClick={() => onSetupLog(c.command)}
                      >
                        Log
                      </Button>
                    )}
                  </li>
                ))}
              </ol>
            </Row>
          )
        )}
        {b.packages.length > 0 && (
          <Row label="Packages">
            <span className="font-mono">{packages.join(', ')}</span>
            {(hidden > 0 || b.packages_more > 0) && !allPackages && (
              <Button
                variant="link"
                size="sm"
                className="ml-1"
                onClick={() => setAllPackages(true)}
              >
                +{(hidden + b.packages_more).toLocaleString()} more
              </Button>
            )}
            {allPackages && b.packages_more > 0 && (
              <span className="text-fg-muted">
                {' '}
                and {b.packages_more.toLocaleString()} not listed
              </span>
            )}
          </Row>
        )}
        {cache && (
          <Row label="Cache">
            {cache}
            {b.cache_detail && (
              <span className="text-fg-muted"> · {b.cache_detail}</span>
            )}
          </Row>
        )}
        {resources.length > 0 && (
          <Row label="Resources">{resources.join(' · ')}</Row>
        )}
        {used.length > 0 && <Row label="Used">{used.join(' · ')}</Row>}
        {(b.runner || b.sandbox) && (
          <Row label="Ran on">
            {[b.runner, b.sandbox].filter(Boolean).join(' · ')}
            {b.sandbox_reused != null && (
              <span className="text-fg-muted">
                {' · '}
                {b.sandbox_reused ? 'sandbox reused' : 'new sandbox'}
              </span>
            )}
          </Row>
        )}
      </ol>
    </div>
  )
}
