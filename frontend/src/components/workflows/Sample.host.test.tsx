import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from '../../hooks/useTheme'
import { SampleBar, SampleChoice, SampleProvider, useSample } from './Sample'

const tryOnHost = vi.hoisted(() => vi.fn())
const uploadBatch = vi.hoisted(() => vi.fn())
vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]), tryOnHost },
}))
vi.mock('../../api/files', async (original) => ({
  ...(await original<typeof import('../../api/files')>()),
  filesApi: { uploadBatch },
}))
const record = {
  id: 'r1',
  natural_name: 'Rec',
  schema_name: 'sel',
  data: {},
}
vi.mock('../../api/records', async (original) => ({
  ...(await original<typeof import('../../api/records')>()),
  recordsApi: {
    listAll: vi.fn(async () => ({ items: [record], total: 1 })),
    get: vi.fn(async () => record),
  },
}))
vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['hosted_runs']),
  useHasFeature: () => () => true,
}))

// The explorer is tested on its own; here only what the page hands it and
// what it does with a pick.
const explorerProps = vi.hoisted(() => ({ current: null as unknown }))
vi.mock('../explorer/RecordsExplorer', () => ({
  RecordsExplorer: (props: {
    lockedSchema?: string
    pickLabel?: string
    onPick?: (r: { id: string; natural_name: string | null }) => void
  }) => {
    explorerProps.current = props
    return (
      <button onClick={() => props.onPick?.({ id: 'r9', natural_name: 'R9' })}>
        {props.pickLabel}
      </button>
    )
  },
}))

const ref = {
  sha256: 'a'.repeat(64),
  filename: 'scan.txt',
  size: 4,
  volume: 'default',
}

function show() {
  window.matchMedia ??= ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ThemeProvider>
        <MemoryRouter>
          <SampleProvider
            stem="w"
            schema="sel"
            kind="Selection"
            asks={[{ name: 'scans', label: 'Scans' }]}
          >
            <SampleBar base="/w" content="v1" scripts={{}} />
          </SampleProvider>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('testing where the host runs it, with files', () => {
  beforeEach(() => {
    localStorage.clear()
    tryOnHost.mockReset()
    uploadBatch.mockReset()
    tryOnHost.mockResolvedValue({ sampled: false, trials: [] })
  })

  it('stores the start files once and names them', async () => {
    uploadBatch.mockResolvedValue({ files: [ref], stopped: null })
    const user = userEvent.setup()
    show()
    await user.upload(
      await screen.findByLabelText('Files for Scans'),
      new File(['scan'], 'scan.txt'),
    )
    const test = await screen.findByRole('button', { name: /^Test$/ })
    await waitFor(() => expect(test).toBeEnabled())
    await user.click(test)
    await waitFor(() => expect(tryOnHost).toHaveBeenCalledTimes(1))
    await user.click(test)
    await waitFor(() => expect(tryOnHost).toHaveBeenCalledTimes(2))
    expect(uploadBatch).toHaveBeenCalledTimes(1)
    expect(tryOnHost.mock.calls[1][8]).toEqual({ scans: [ref] })
  })

  it('says so when the files can’t be sent', async () => {
    uploadBatch.mockRejectedValue(new Error('You can’t add files here.'))
    const user = userEvent.setup()
    show()
    await user.upload(
      await screen.findByLabelText('Files for Scans'),
      new File(['scan'], 'scan.txt'),
    )
    const test = await screen.findByRole('button', { name: /^Test$/ })
    await waitFor(() => expect(test).toBeEnabled())
    await user.click(test)
    expect(
      await screen.findByText(
        'The files couldn’t be sent: You can’t add files here.',
      ),
    ).toBeInTheDocument()
    expect(tryOnHost).not.toHaveBeenCalled()
  })
})

function Chosen() {
  const s = useSample()
  return <output aria-label="chosen">{s.chosen}</output>
}

describe('choosing the sample', () => {
  it('lists the kind in the explorer and a row pick becomes the sample', async () => {
    localStorage.clear()
    const done = vi.fn()
    const user = userEvent.setup()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <SampleProvider stem="w" schema="sel" kind="Selection" asks={[]}>
            <SampleChoice onDone={done} />
            <Chosen />
          </SampleProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(
      screen.getByText(
        'Every test uses this Selection. A test changes nothing.',
      ),
    ).toBeInTheDocument()
    expect(explorerProps.current).toMatchObject({ lockedSchema: 'sel' })
    await user.click(screen.getByRole('button', { name: 'Test on this' }))
    expect(done).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('chosen')).toHaveTextContent('r9')
  })
})
