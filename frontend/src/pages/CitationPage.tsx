import { DetailSkeleton, ErrorState, Page } from '../components/ui'
import { CitationEditor } from '../components/citation/CitationEditor'
import { useCitation, useUpdateCitation } from '../hooks/useCitation'
import { errorMessage } from '../lib/errors'

const TRAIL = [{ label: 'Releases', to: '/releases' }, { label: 'Citation' }]

/** The project's citation: who made the data, its licence, who paid, and
 * related works. Each release made from now on freezes a copy of it. */
export default function CitationPage() {
  const { data, isLoading, error } = useCitation()
  const update = useUpdateCitation()
  if (!data) {
    return (
      <Page
        breadcrumbs={TRAIL}
        title="Citation"
        loading={isLoading ? <DetailSkeleton /> : undefined}
        error={error ? <ErrorState message={errorMessage(error)} /> : undefined}
      />
    )
  }
  return (
    <CitationEditor
      initial={data}
      about
      breadcrumbs={TRAIL}
      title="Citation"
      info="What a citation of this project's data says. Each release made from now on keeps a copy of it, frozen when it is made."
      save={(c) => update.mutateAsync(c)}
      saving={update.isPending}
      error={update.error}
    />
  )
}
