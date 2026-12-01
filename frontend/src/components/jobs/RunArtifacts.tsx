import { useState } from 'react'
import { downloadArtifact, type RunArtifact } from '../../api/workflows'
import { saveBlob } from '../files/fileFlows'
import { Button } from '../ui'

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** What a run kept with `civex artifact upload`, each a zip to download. */
export default function RunArtifacts({
  runId,
  artifacts,
}: {
  runId: string
  artifacts: RunArtifact[]
}) {
  const [error, setError] = useState<string | null>(null)
  if (artifacts.length === 0) return null
  return (
    <section aria-label="Artifacts">
      <h3 className="mb-2 text-sm font-medium text-fg">Artifacts</h3>
      <ul className="divide-y divide-border-muted rounded-md border border-border">
        {artifacts.map((a) => (
          <li
            key={a.name}
            className="flex items-center justify-between gap-3 px-4 py-2 text-sm"
          >
            <span className="min-w-0 truncate">
              {a.name}
              <span className="ml-2 text-fg-muted">{size(a.size)}</span>
            </span>
            <Button
              size="sm"
              onClick={() =>
                downloadArtifact(a, runId)
                  .then((got) => {
                    setError(null)
                    saveBlob(got.blob, got.filename)
                  })
                  .catch((e: Error) => setError(e.message))
              }
            >
              Download
            </Button>
          </li>
        ))}
      </ul>
      {error && <p className="mt-2 text-sm text-danger">{error}</p>}
    </section>
  )
}
