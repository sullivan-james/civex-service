import { useState } from 'react'
import { Link } from 'react-router'
import { useFileInfo } from '../../hooks/useFiles'
import { useHasFeature } from '../../hooks/useFeatures'
import { Badge, Button, Skeleton } from '../ui'
import { Network } from '../ui/icons'
import { errorMessage } from '../../lib/errors'
import { formatSize } from '../../utils/storage'
import { useVolumeLabel } from '../../hooks/useStore'

function CopyButton({ text, label }: { text: string; label: string }) {
  const [said, setSaid] = useState<'Copied' | "Couldn't copy" | null>(null)
  return (
    <>
      <Button
        size="sm"
        variant="link"
        aria-label={label}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text)
            setSaid('Copied')
          } catch {
            // No clipboard (a page not served over https): say so, and the
            // text is there to select by hand.
            setSaid("Couldn't copy")
          }
          setTimeout(() => setSaid(null), 1500)
        }}
      >
        {said ?? 'Copy'}
      </Button>
      {/* The button is named for what it copies, so what happened is said
          here for a screen reader. */}
      <span role="status" className="sr-only">
        {said}
      </span>
    </>
  )
}

/** Where a file's content actually is, and everything that uses it. Opened
 * from a file's location chip in advanced mode. A file is stored once however
 * many records use it, so "used by" is how to see what shares it. */
export function FileInfoPanel({ sha256 }: { sha256: string }) {
  const { data, isLoading, error } = useFileInfo(sha256)
  const name = useVolumeLabel()

  if (isLoading)
    return (
      <div className="w-96 max-w-full space-y-2 p-3" aria-hidden="true">
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-2/3" />
      </div>
    )
  if (error || !data)
    return (
      <p role="alert" className="w-96 max-w-full p-3 text-xs text-danger">
        {error ? errorMessage(error) : 'Nothing is known about this file.'}
      </p>
    )

  return (
    <div className="w-96 max-w-full space-y-3 p-3 text-xs">
      <section aria-label="Stored on">
        <h3 className="mb-1 font-semibold text-fg">Stored on</h3>
        {data.copies.length === 0 ? (
          <p className="text-attention">Not on any drive here.</p>
        ) : (
          <ul className="space-y-2">
            {data.copies.map((copy) => (
              <li key={copy.volume} className="space-y-0.5">
                <p className="flex flex-wrap items-center gap-1.5 text-fg">
                  <span className="font-medium">{name(copy.volume)}</span>
                  {copy.network && (
                    <Badge variant="accent">
                      <Network size={10} className="mr-1" aria-hidden="true" />
                      Network
                    </Badge>
                  )}
                  {copy.state !== 'online' && (
                    <Badge variant="danger">
                      {copy.state.replace('_', ' ')}
                    </Badge>
                  )}
                  <span className="text-fg-muted">
                    {copy.records > 0
                      ? `· used by ${copy.records.toLocaleString()} ${copy.records === 1 ? 'record' : 'records'}`
                      : '· used by nothing (a clean-up removes it)'}
                  </span>
                </p>
                <p className="flex items-start gap-2">
                  <span className="min-w-0 break-all font-mono text-fg-muted">
                    {copy.path}
                  </span>
                  <CopyButton
                    text={copy.path}
                    label={`Copy path on ${name(copy.volume)}`}
                  />
                </p>
                {copy.present === null && (
                  <p className="text-attention">
                    Recorded here, but the drive can&apos;t be checked right
                    now.
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
        {data.copies.length > 1 && (
          <p className="mt-1 text-fg-muted">
            The same content is on {data.copies.length} volumes.
          </p>
        )}
      </section>

      <section aria-label="Content">
        <h3 className="mb-1 font-semibold text-fg">Content</h3>
        <p className="flex items-start gap-2">
          <span className="min-w-0 break-all font-mono text-fg-muted">
            {data.sha256}
          </span>
          <CopyButton text={data.sha256} label="Copy hash" />
        </p>
        <p className="text-fg-muted">{formatSize(data.size)}</p>
      </section>

      <section aria-label="Used by">
        <h3 className="mb-1 font-semibold text-fg">Used by</h3>
        <p className="text-fg-muted">
          {data.records} {data.records === 1 ? 'record' : 'records'}
          {data.jobs > 0 &&
            `, ${data.jobs} workflow ${data.jobs === 1 ? 'run' : 'runs'}`}
        </p>
        <DeletedKeepers count={data.deleted_records} />
        <ReleaseKeepers names={data.releases} />
        {data.collections.length > 0 && (
          <ul className="mt-1 space-y-0.5">
            {data.collections.map((c) => (
              <li key={c.id || 'none'} className="text-fg-muted">
                {c.name && c.id ? (
                  <Link
                    to={`/collections/${c.id}`}
                    className="text-accent hover:underline"
                  >
                    {c.name}
                  </Link>
                ) : (
                  <span className="italic">(deleted collection)</span>
                )}{' '}
                · {c.records} {c.records === 1 ? 'record' : 'records'}
              </li>
            ))}
          </ul>
        )}
      </section>

      <Link
        to="/settings/storage"
        className="inline-block text-accent hover:underline"
      >
        Storage settings
      </Link>
    </div>
  )
}

/** Deleted records that still hold a file: said apart from the records that
 * use it, since they don't count until they are restored. */
/** The releases that keep a file: it stays while any of them does. */
export function ReleaseKeepers({ names }: { names?: string[] }) {
  const hasFeature = useHasFeature()
  if (!names?.length) return null
  // Releases are shown only where a host offers them: elsewhere the name is
  // text, never a link to a page that isn't there.
  const linked = hasFeature('releases')
  return (
    <p className="text-xs text-fg-subtle">
      Kept by {names.length === 1 ? 'release' : 'releases'}{' '}
      {names.map((n, i) => (
        <span key={n}>
          {i > 0 && ', '}
          {linked ? (
            <Link
              to={`/releases/${encodeURIComponent(n)}`}
              className="text-accent hover:underline"
            >
              {n}
            </Link>
          ) : (
            n
          )}
        </span>
      ))}
      ; yanking {names.length === 1 ? 'it' : 'them'} gives it up.
    </p>
  )
}

export function DeletedKeepers({ count }: { count?: number }) {
  if (!count) return null
  return (
    <p className="text-xs text-fg-subtle">
      Also kept by {count.toLocaleString()} deleted{' '}
      {count === 1 ? 'record' : 'records'}, while {count === 1 ? 'it' : 'they'}{' '}
      can be restored.
    </p>
  )
}
