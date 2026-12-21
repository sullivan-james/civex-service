import { useParams } from 'react-router'
import { DetailSkeleton, ErrorState, Page } from '../components/ui'
import { CitationEditor } from '../components/citation/CitationEditor'
import { useCorrectRelease, useRelease } from '../hooks/useReleases'
import { errorMessage } from '../lib/errors'
import { formatInstantDate } from '../utils/dates'

/** A release's own copy of the citation, frozen from the project's when the
 * release was made: corrected here (a deposit says what to fix here), never
 * by changing the project's. */
export default function ReleaseCitationPage() {
  const { name = '' } = useParams()
  const { data: release, isLoading, error } = useRelease(name)
  const correct = useCorrectRelease(name)
  const trail = [
    { label: 'Releases', to: '/releases' },
    { label: name, to: `/releases/${encodeURIComponent(name)}` },
    { label: 'Citation' },
  ]
  if (!release) {
    return (
      <Page
        breadcrumbs={trail}
        title="Citation"
        loading={isLoading ? <DetailSkeleton /> : undefined}
        error={error ? <ErrorState message={errorMessage(error)} /> : undefined}
      />
    )
  }
  return (
    <CitationEditor
      // A draft belongs to one release: another release starts afresh.
      key={release.name}
      initial={{
        ...release.citation,
        title: release.title,
        description: release.description,
      }}
      about={false}
      breadcrumbs={trail}
      title={`Citation of ${release.name}`}
      info="This release's own citation. Changing it changes neither the project's nor any other release's."
      note={`Frozen from the project's citation on ${formatInstantDate(release.created_at)}.`}
      save={(c) =>
        correct.mutateAsync({ citation: c }).then((r) => ({
          ...r.citation,
          title: r.title,
          description: r.description,
        }))
      }
      saving={correct.isPending}
      error={correct.error}
    />
  )
}
