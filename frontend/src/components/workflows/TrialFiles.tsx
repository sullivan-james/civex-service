import { Badge } from '../ui'
import { formatSize } from '../../utils/storage'
import { SAFE_IMAGE, type TrialFile } from '../../utils/trialFiles'

const WORDS: Record<TrialFile['action'], string> = {
  added: 'Would be added',
  replaced: 'Would replace',
  removed: 'Would be removed',
}

/** The files a trial would add, replace or drop on a record: name, kind and
 * size, with a small text or image file shown inline. Nothing was stored. */
export function TrialFiles({ files }: { files: TrialFile[] }) {
  if (files.length === 0) return null
  return (
    <ul aria-label="Files" className="divide-y divide-border-muted text-sm">
      {files.map((f) => {
        const preview = f.preview
        return (
          <li key={`${f.field}:${f.sha256}`} className="space-y-1.5 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={
                  f.action === 'added'
                    ? 'success'
                    : f.action === 'removed'
                      ? 'danger'
                      : 'accent'
                }
              >
                {WORDS[f.action]}
              </Badge>
              <span className="font-medium break-all">{f.filename}</span>
              <span className="text-xs text-fg-muted">
                {f.kind}
                {f.size !== null && ` · ${formatSize(f.size)}`} · {f.label}
              </span>
            </div>
            {f.was && f.was !== f.filename && (
              <p className="text-xs text-fg-muted">Now: {f.was}</p>
            )}
            {preview?.kind === 'text' && preview.text && (
              <pre
                aria-label={`${f.filename} preview`}
                className="max-h-32 overflow-auto rounded border border-border bg-canvas-inset p-2 font-mono text-xs whitespace-pre-wrap"
              >
                {preview.text}
              </pre>
            )}
            {preview?.kind === 'image' &&
              preview.data_url &&
              SAFE_IMAGE.test(preview.data_url) && (
                <img
                  src={preview.data_url}
                  alt={`${f.filename} preview`}
                  className="max-h-40 rounded border border-border"
                />
              )}
          </li>
        )
      })}
    </ul>
  )
}
