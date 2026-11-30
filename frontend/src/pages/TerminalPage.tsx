import { Page } from '../components/ui'
import { XTerm } from '../components/terminal/XTerm'

export default function TerminalPage() {
  return (
    <Page title="Terminal" info="A shell running in the civex server process.">
      <XTerm path="/terminal/ws" />
    </Page>
  )
}
