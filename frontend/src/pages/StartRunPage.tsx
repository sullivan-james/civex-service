import { useLocation, useNavigate, useParams } from 'react-router'
import { Page, useToast } from '../components/ui'
import { ErrorState, LoadingState } from '../components/ui/States'
import { StartRunForm } from '../components/workflows/StartRunForm'
import { useWorkflows } from '../hooks/useWorkflows'
import { useRecord } from '../hooks/useRecords'
import { useCollection } from '../hooks/useCollections'
import { recordTrail } from '../utils/recordTrail'
import { errorMessage } from '../lib/errors'

/** Start a workflow on a record when it asks for something first (files, or
 * values to give): a page of its own under the record, back to the record's
 * runs once it has started. */
export default function StartRunPage() {
  const { id = '', stem = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const toast = useToast()
  const { data: record } = useRecord(id)
  const { data: collection } = useCollection(record?.dataset_id ?? '')
  const { data: workflows, isLoading, error } = useWorkflows()
  const workflow = workflows?.find((w) => w.stem === stem && !w.cant_read)
  // Back to where the run was asked for (the record, a list), not its Runs tab.
  const from = (location.state as { from?: unknown } | null)?.from
  const back = typeof from === 'string' ? from : `/records/${id}`
  const crumbs = record
    ? recordTrail(collection, [...(record.ancestors ?? []), record])
    : []

  if (isLoading) return <Page breadcrumbs={crumbs} loading={<LoadingState />} />
  if (!workflow)
    return (
      <Page
        breadcrumbs={crumbs}
        error={
          <ErrorState
            message={
              !workflows && error ? errorMessage(error) : 'Workflow not found'
            }
          />
        }
      />
    )
  return (
    <Page
      breadcrumbs={[...crumbs, { label: `Run ${workflow.name}` }]}
      title={`Run ${workflow.name}`}
    >
      <StartRunForm
        workflow={workflow}
        recordId={id}
        onCancel={() => navigate(back)}
        onStarted={() => {
          toast.success(`Started ${workflow.name}.`)
          navigate(back, { replace: true })
        }}
      />
    </Page>
  )
}
