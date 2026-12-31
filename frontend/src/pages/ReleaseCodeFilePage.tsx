import { useParams } from 'react-router'
import { DetailSkeleton, ErrorState, Page } from '../components/ui'
import { codeFileNote } from '../components/releases/codeFiles'
import { useReleaseCodeFile } from '../hooks/useReleases'
import { errorMessage } from '../lib/errors'

/** One workflow file of a release, read-only, for its maker to read before
 * confirming the release's code; the line the secret check flagged is
 * marked. A file that is not text, or over 1 MiB, is named, not shown. */
export default function ReleaseCodeFilePage() {
  const { name = '', '*': path = '' } = useParams()
  const { data, isLoading, error } = useReleaseCodeFile(name, path)
  const trail = [
    { label: 'Releases', to: '/releases' },
    { label: name, to: `/releases/${encodeURIComponent(name)}` },
    { label: path },
  ]
  const note = data && codeFileNote(data.file)
  return (
    <Page
      breadcrumbs={trail}
      title={path}
      loading={isLoading ? <DetailSkeleton /> : undefined}
      error={error ? <ErrorState message={errorMessage(error)} /> : undefined}
    >
      {data && (
        <>
          {note && (
            <p
              className={`mb-3 text-sm ${data.file.flag ? 'text-danger' : 'text-fg-muted'}`}
            >
              {note}
            </p>
          )}
          {data.text === null ? (
            <p className="text-sm text-fg-muted">
              Not shown: not text, or over 1 MiB.
            </p>
          ) : (
            <pre
              // Long lines scroll sideways: focusable, so the arrow keys can
              // scroll it too.
              tabIndex={0}
              role="region"
              aria-label={`Text of ${path}`}
              className="overflow-x-auto border border-border text-sm focus-visible:outline-2 focus-visible:outline-accent"
            >
              {data.text.split('\n').map((line, i) => (
                <div
                  key={i}
                  data-flagged={i + 1 === data.file.line || undefined}
                  className={
                    i + 1 === data.file.line ? 'bg-danger-subtle' : undefined
                  }
                >
                  <span className="inline-block w-12 select-none pr-3 text-right text-fg-muted">
                    {i + 1}
                  </span>
                  {line}
                </div>
              ))}
            </pre>
          )}
        </>
      )}
    </Page>
  )
}
