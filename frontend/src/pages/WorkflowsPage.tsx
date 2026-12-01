import { Page, Button } from '../components/ui'
import { WorkflowsPanel } from '../components/workflows/WorkflowsPanel'

export default function WorkflowsPage() {
  return (
    <Page
      title="Workflows"
      info="Things that happen to your records by themselves, or when you ask."
      action={
        <Button to="/workflows/new" variant="primary">
          + New workflow
        </Button>
      }
    >
      <WorkflowsPanel />
    </Page>
  )
}
