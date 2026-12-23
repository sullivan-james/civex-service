import { useMutation } from '@tanstack/react-query'
import { runsApi, type RunKept as Kept } from '../../api/workflows'
import { saveBlob } from '../files/fileFlows'
import { Button } from '../ui'
import { formatBytes } from '../../utils/format'

/** What a run keeps to download ("Keep to download" on a step). */
export default function RunKept({
  runId,
  kept,
}: {
  runId: string
  kept: Kept[]
}) {
  const get = useMutation({
    mutationFn: (port: string) => runsApi.downloadKept(runId, port),
    onSuccess: (got, port) => saveBlob(got.blob, got.filename ?? port),
  })
  if (kept.length === 0) return null
  return (
    <section aria-label="Kept files">
      <h3 className="mb-2 text-sm font-medium text-fg">Kept files</h3>
      <ul className="divide-y divide-border-muted rounded-md border border-border">
        {kept.map((k) => (
          <li
            key={k.port}
            className="flex items-center justify-between gap-3 px-4 py-2 text-sm"
          >
            <span className="min-w-0 truncate">
              {k.port}
              <span className="ml-2 text-fg-muted">
                {k.files > 1 && `${k.files.toLocaleString()} files · `}
                {formatBytes(k.size)}
              </span>
            </span>
            <Button
              size="sm"
              aria-label={`Download ${k.port}`}
              disabled={k.files === 0 || get.isPending}
              onClick={() => get.mutate(k.port)}
            >
              Download
            </Button>
          </li>
        ))}
      </ul>
      {get.error && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {get.error.message}
        </p>
      )}
    </section>
  )
}
