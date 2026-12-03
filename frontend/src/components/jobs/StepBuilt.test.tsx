import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import StepBuilt from './StepBuilt'
import { preparedText } from '../../utils/stepBuilt'

const built = {
  image: 'python:3.12-slim',
  digest: 'sha256:0123456789abcdef0123456789',
  image_pulled: true,
  image_seconds: 2,
  setup: [
    { command: 'pip install numpy', seconds: 30, exit_code: 0 },
    { command: 'apt-get install -y gdal', seconds: 7, exit_code: 1 },
  ],
  setup_seconds: 37,
  packages: Array.from({ length: 15 }, (_, i) => `pkg${i}==1.${i}`),
  packages_more: 5,
  cache_restored: true,
  cpu: 0.5,
  memory_mb: 512,
  peak_memory_mb: 120.4,
  scratch_mb: 2048,
  scratch_peak_mb: 340,
  runner: 'hetzner-1',
  sandbox: 'gVisor',
  sandbox_reused: false,
  sandbox_seconds: 2,
}

describe('StepBuilt', () => {
  it('tells how the environment was made, in order', async () => {
    render(<StepBuilt built={built} />)
    expect(preparedText(built)).toBe(
      'Set up in 41s: image 2s · setup 37s · sandbox 2s',
    )
    expect(screen.queryByText(/Set up in/)).toBeNull() // on the step's line
    expect(screen.getByText('python:3.12-slim')).toBeInTheDocument()
    expect(screen.getByText(/pulled in/)).toBeInTheDocument()
    expect(screen.getByText('exit 1')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Peak memory 120 MB of 512 · CPU time not measured · Peak scratch 340 MB of 2,048',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/new sandbox/)).toBeInTheDocument()
    expect(screen.queryByText(/pkg14/)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: '+8 more' }))
    expect(screen.getByText(/pkg14==1.14/)).toBeInTheDocument()
    expect(screen.getByText(/and 5 not listed/)).toBeInTheDocument()
  })

  it('says a reused environment instead of its commands', () => {
    render(
      <StepBuilt
        built={{
          ...built,
          setup_reused_from: '2026-11-30T10:00:00Z',
          setup: [],
        }}
      />,
    )
    expect(
      screen.getByText(/Reused an environment prepared/),
    ).toBeInTheDocument()
    expect(screen.queryByText('pip install numpy')).toBeNull()
  })

  it('marks reused setup lines and says where this set up started', () => {
    const at = new Date(Date.now() - 12 * 60_000).toISOString()
    const logs: string[] = []
    render(
      <StepBuilt
        built={{
          ...built,
          setup: [
            { command: 'apt-get update', reused: true, built_at: at },
            { command: 'pip install numpy', seconds: 30, exit_code: 0 },
          ],
        }}
        onSetupLog={(c) => logs.push(c)}
      />,
    )
    expect(
      screen.getByText(
        'Line 1 reused from an earlier set up (built 12 min ago); set up from line 2',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText('reused · built 12 min ago')).toBeInTheDocument()
    // only the line this run ran has a log
    expect(screen.getAllByRole('button', { name: 'Log' })).toHaveLength(1)
  })

  it('reads an older all-reused report from its flag alone', () => {
    render(
      <StepBuilt
        built={{
          ...built,
          setup_reused_from: new Date(Date.now() - 2 * 3600_000).toISOString(),
          setup: [{ command: 'pip install numpy', seconds: 16, exit_code: 0 }],
        }}
        onSetupLog={() => {}}
      />,
    )
    expect(
      screen.getByText('Reused from an earlier set up (built 2 h ago)'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/exit 0/)).toBeNull()
    expect(screen.queryByRole('button', { name: 'Log' })).toBeNull()
  })

  it('leaves out what was not said', () => {
    expect(preparedText({ setup: [], packages: [], packages_more: 0 })).toBe('')
    const { container } = render(<StepBuilt facts={{}} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('resource and CPU wording', () => {
  it('says what a step may use and what CPU time comes to', async () => {
    const { resourcesText, cpuTimeText, cpuAverageText } =
      await import('../../utils/stepBuilt')
    expect(resourcesText({ cpu: 1, memory_mb: 512, scratch_mb: 2048 })).toBe(
      'Up to 1 CPU core · 512 MB memory · 2,048 MB scratch',
    )
    expect(resourcesText({ cpu: 2 })).toBe('Up to 2 CPU cores')
    expect(resourcesText({})).toBe('')
    expect(cpuTimeText(1.84, 3.1, 1)).toBe(
      'CPU time 1.8 s, about 0.59 of 1 core',
    )
    expect(cpuTimeText(1.84)).toBe('CPU time 1.8 s')
    expect(cpuAverageText(0.59, 1)).toBe('0.59 of 1 core on average')
  })
})
