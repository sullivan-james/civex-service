import { useSearchParams } from 'react-router'
import { FileImportWizard } from '../components/fileImport/FileImportWizard'
import { ErrorState, Page } from '../components/ui'
import { usePermissions } from '../hooks/useMe'
import { useCanImportFolders } from '../hooks/useFileImports'

/** "Import files": a folder on this computer into a collection, one record
 * per file, fields read from the folder and file names. `?saved=` starts from
 * a saved import, `?collection=` from a collection. */
export default function FileImportPage() {
  const [params] = useSearchParams()
  const offered = useCanImportFolders()
  const { canSomewhere, why } = usePermissions()
  const allowed = canSomewhere('write_records') && canSomewhere('add_files')
  return (
    <Page
      title="Import files"
      error={
        !offered ? (
          <ErrorState message="Bringing in folders works in Civex Desktop." />
        ) : !allowed ? (
          <ErrorState message={why('add_files')} />
        ) : undefined
      }
    >
      <FileImportWizard
        initialSaved={params.get('saved')}
        initialCollection={params.get('collection')}
      />
    </Page>
  )
}
