import { pluralise } from '../../lib/utils'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  workflowsApi,
  type WorkflowChange,
  type WorkflowVersion,
} from '../../api/workflows'
import { Badge, Button, Card } from '../ui'
import { formatTimestamp } from '../../utils/dates'
import { diffText, type Seg } from '../../utils/textDiff'
import { errorMessage } from '../../lib/errors'

const changeText = (c: WorkflowChange) =>
  c.kind === 'on'
    ? 'Turned on'
    : c.kind === 'off'
      ? 'Turned off'
      : `Version ${c.to_version} used${c.from_version ? ` (was ${c.from_version})` : ''}`

/** A workflow's versions (who, when, how many runs) and every change of which
 * one runs; a version opens beside the one before it. */
export function WorkflowHistory({ stem }: { stem: string }) {
  const qc = useQueryClient()
  const { data, error } = useQuery({
    queryKey: ['workflows', stem, 'history'],
    queryFn: () => workflowsApi.history(stem),
  })
  const [params] = useSearchParams()
  // A run's page links here with the version it ran.
  const asked = Number(params.get('version'))
  const [open, setOpen] = useState<number | null>(
    Number.isInteger(asked) && asked > 0 ? asked : null,
  )
  // Beside the one before it, or (asked) beside the running version.
  const [withRunning, setWithRunning] = useState(false)
  const use = useMutation({
    mutationFn: (v: number) => workflowsApi.use(stem, v),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['workflows'] })
    },
  })
  if (error) return <p className="text-sm text-danger">{errorMessage(error)}</p>
  if (!data) return <p className="text-sm text-fg-muted">Loading…</p>
  const versions = [...data.versions].sort((a, b) => b.version - a.version)
  return (
    <div className="flex min-w-0 max-w-5xl flex-col gap-6">
      <Card title="Versions">
        {versions.length === 0 ? (
          <p className="text-sm text-fg-muted">None yet</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {versions.map((v) => (
              <li
                key={v.version}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2"
              >
                <Button
                  size="sm"
                  variant="link"
                  aria-expanded={open === v.version}
                  onClick={() => {
                    setOpen(open === v.version ? null : v.version)
                    setWithRunning(false)
                  }}
                >
                  Version {v.version}
                </Button>
                {v.version === data.running && (
                  <Badge variant="success">Runs</Badge>
                )}
                <span className="text-fg-muted">
                  {[v.by, formatTimestamp(v.at, { seconds: false })]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
                <span className="text-fg-muted">
                  {pluralise(v.runs, 'run')}
                </span>
                {v.version !== data.running && (
                  <Button
                    size="sm"
                    className="ml-auto"
                    disabled={use.isPending}
                    onClick={() => use.mutate(v.version)}
                  >
                    Use this version
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {use.error && (
          <p className="text-sm text-danger">{errorMessage(use.error)}</p>
        )}
      </Card>
      {open !== null && (
        <div className="flex flex-col gap-2">
          {data.running !== null && open !== data.running && (
            <Button
              size="sm"
              variant="ghost"
              className="self-start"
              aria-pressed={withRunning}
              onClick={() => setWithRunning(!withRunning)}
            >
              {withRunning
                ? 'Compare with the one before'
                : 'Compare with running'}
            </Button>
          )}
          <VersionDiff
            stem={stem}
            version={open}
            before={
              withRunning && data.running !== null && open !== data.running
                ? data.running
                : (versions.find((v) => v.version < open)?.version ?? null)
            }
          />
        </div>
      )}
      <Card title="Changes">
        {data.changes.length === 0 ? (
          <p className="text-sm text-fg-muted">None yet</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {data.changes.map((c, i) => (
              <li key={i} className="flex flex-wrap gap-x-3 py-2">
                <span>{changeText(c)}</span>
                <span className="text-fg-muted">
                  {[c.by, formatTimestamp(c.at, { seconds: false })]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

function useVersion(stem: string, v: number | null) {
  return useQuery({
    queryKey: ['workflows', stem, 'versions', v],
    queryFn: () => workflowsApi.version(stem, v!),
    enabled: v !== null,
    staleTime: Infinity,
  })
}

/** One version beside the one before it: the YAML, then each file that
 * differs. Side by side when wide, one above the other on a phone. */
function VersionDiff({
  stem,
  version,
  before,
}: {
  stem: string
  version: number
  before: number | null
}) {
  const now = useVersion(stem, version)
  const old = useVersion(stem, before)
  if (now.error)
    return <p className="text-sm text-danger">{errorMessage(now.error)}</p>
  if (!now.data || (before !== null && !old.data))
    return <p className="text-sm text-fg-muted">Loading…</p>
  const pairs = filePairs(old.data ?? null, now.data)
  return (
    <Card
      title={
        before === null
          ? `Version ${version}`
          : `Version ${before} → ${version}`
      }
    >
      <div className="flex flex-col gap-4">
        {pairs.map((p) => (
          <section key={p.path} aria-label={p.path} className="min-w-0">
            <h3 className="mb-1 font-mono text-xs text-fg-muted">{p.path}</h3>
            <SideBySide a={p.a} b={p.b} />
          </section>
        ))}
        {pairs.length === 0 && (
          <p className="text-sm text-fg-muted">Same as version {before}</p>
        )}
      </div>
    </Card>
  )
}

interface Pair {
  path: string
  a: string | null
  b: string | null
}

/** The workflow's YAML and each file, where the two versions differ. */
export function filePairs(
  a: WorkflowVersion | null,
  b: WorkflowVersion,
): Pair[] {
  const text = (v: WorkflowVersion | null, path: string) => {
    const f = v?.files.find((x) => x.path === path)
    return f ? (f.text ?? `(${f.size.toLocaleString('en')} bytes)`) : null
  }
  const paths = [
    ...new Set([
      ...(a?.files ?? []).map((f) => f.path),
      ...b.files.map((f) => f.path),
    ]),
  ].sort()
  const out: Pair[] = []
  if (!a || a.content !== b.content)
    out.push({ path: 'workflow.yaml', a: a?.content ?? null, b: b.content })
  for (const p of paths) {
    const fa = a?.files.find((x) => x.path === p)
    const fb = b.files.find((x) => x.path === p)
    if (a && fa?.sha256 === fb?.sha256) continue
    out.push({ path: p, a: a ? text(a, p) : null, b: text(b, p) })
  }
  return out
}

function SideBySide({ a, b }: { a: string | null; b: string | null }) {
  const d = a !== null && b !== null ? diffText(a, b) : null
  const pane = (segs: Seg[] | null, whole: string | null, label: string) => (
    <pre
      aria-label={label}
      className="max-h-96 min-w-0 overflow-auto whitespace-pre-wrap rounded border border-border bg-canvas-inset p-2 font-mono text-xs [overflow-wrap:anywhere]"
    >
      {whole === null ? (
        <span className="text-fg-muted">None</span>
      ) : segs ? (
        segs.map((s, i) =>
          s.changed ? (
            <mark
              key={i}
              className={
                label === 'Before' ? 'bg-danger-subtle' : 'bg-success-subtle'
              }
            >
              {s.text}
            </mark>
          ) : (
            <span key={i}>{s.text}</span>
          ),
        )
      ) : (
        whole
      )}
    </pre>
  )
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
      {pane(d?.left ?? null, a, 'Before')}
      {pane(d?.right ?? null, b, 'After')}
    </div>
  )
}
