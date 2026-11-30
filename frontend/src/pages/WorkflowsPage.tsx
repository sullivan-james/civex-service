import { useNavigate } from 'react-router'
import { Page, Button, Card } from '../components/ui'
import { WorkflowsPanel } from '../components/workflows/WorkflowsPanel'
import { WORKFLOW_TEMPLATES } from '../utils/workflowTemplates'

export default function WorkflowsPage() {
  const navigate = useNavigate()
  return (
    <Page
      title="Workflows"
      info="Things that happen to your records by themselves, or when you ask. While this project shares with a server, the workflows in its library are listed too: publish yours, install others'."
      action={
        <Button to="/workflows/new" variant="primary">
          + New workflow
        </Button>
      }
    >
      <WorkflowsPanel />
      <section aria-label="Start from an example" className="mt-8 space-y-3">
        <h2 className="text-sm font-semibold">Start from an example</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {WORKFLOW_TEMPLATES.map((t) => (
            <Card
              key={t.id}
              variant="interactive"
              title={t.title}
              onClick={() =>
                navigate(`/workflows/new?template=${encodeURIComponent(t.id)}`)
              }
            >
              <p className="text-sm text-fg-muted">{t.description}</p>
            </Card>
          ))}
        </div>
      </section>
    </Page>
  )
}
