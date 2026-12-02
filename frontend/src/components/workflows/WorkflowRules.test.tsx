import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { WorkflowRules } from './WorkflowRules'
import { workflowsApi, type WorkflowRules as Rules } from '../../api/workflows'

const rules = (chosen: string[]): Rules => ({
  rules: [
    { key: 'run', label: 'Who can run', help: 'Anyone who can edit', chosen },
  ],
  choices: [{ id: 'l1', name: 'Leads', count: 2 }],
  manage_url: '/settings/labels',
  can_edit: true,
})

vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { setRules: vi.fn() },
}))

describe('WorkflowRules', () => {
  it('says what nothing chosen means and saves a tick', async () => {
    vi.mocked(workflowsApi.setRules).mockResolvedValue(rules(['l1']))
    render(
      <QueryClientProvider client={new QueryClient()}>
        <WorkflowRules stem="w" rules={rules([])} />
      </QueryClientProvider>,
    )
    expect(screen.getByText('Anyone who can edit')).toBeInTheDocument()
    await userEvent
      .setup()
      .click(screen.getByRole('checkbox', { name: 'Leads (2)' }))
    expect(workflowsApi.setRules).toHaveBeenCalledWith('w', { run: ['l1'] })
    expect(
      screen.getByRole('link', { name: 'Change who is in each' }),
    ).toHaveAttribute('href', '/settings/labels')
  })
})
