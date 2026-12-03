import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from '../../hooks/useTheme'
import { SampleBar, SampleProvider, useSample } from './Sample'

const tryIt = vi.hoisted(() => vi.fn())
const download = vi.hoisted(() => vi.fn())
vi.mock('../../hooks/useWorkflows', () => ({
  useStepTrial: () => ({ mutateAsync: tryIt }),
}))
vi.mock('../../api/fileAccess', async (original) => ({
  ...(await original<typeof import('../../api/fileAccess')>()),
  fileAccessApi: { download },
}))
const record = { id: 'r1', natural_name: 'Rec', schema_name: 'sel', data: {} }
vi.mock('../../api/records', async (original) => ({
  ...(await original<typeof import('../../api/records')>()),
  recordsApi: {
    listAll: vi.fn(async () => ({ items: [record], total: 1 })),
    get: vi.fn(async () => record),
  },
}))
vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set<string>(),
  useHasFeature: () => () => true,
}))

const away = {
  record_id: 'r1',
  sha256: 'a'.repeat(64),
  filename: 'recording.wav',
  size: 4,
}
const answer = (result: object) => ({
  sampled: false,
  trials: [{ record_id: 'r1', name: 'Rec', result }],
})
const notHere = answer({
  ok: false,
  steps: [],
  changes: [],
  would_start: {},
  error: {
    kind: 'files_not_here',
    message: 'recording.wav isn’t on this computer.',
  },
  log: null,
  files_not_here: [away],
})
const ran = answer({
  ok: true,
  steps: [],
  changes: [],
  would_start: {},
  error: null,
  log: null,
})

function Peek() {
  const { last } = useSample()
  return <output aria-label="last test">{last ? 'kept' : 'none'}</output>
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
          <SampleProvider stem="w" schema="sel" kind="Selection" asks={[]}>
            <SampleBar base="/w" content="v1" scripts={{}} stepIds={['a']} />
            <Peek />
          </SampleProvider>
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('a test whose record has a file only on the server', () => {
  beforeEach(() => {
    localStorage.clear()
    tryIt.mockReset()
    download.mockReset()
  })

  it('asks to download it, then downloads it and tests', async () => {
    tryIt.mockResolvedValueOnce(notHere).mockResolvedValueOnce(ran)
    download.mockResolvedValue({
      fetched: 1,
      listed: 1,
      absent: 0,
      absent_where: [],
    })
    const user = userEvent.setup()
    show()
    const test = await screen.findByRole('button', { name: /^Test$/ })
    await waitFor(() => expect(test).toBeEnabled())
    await user.click(test)

    expect(
      await screen.findByText(
        /recording\.wav isn’t on this computer\. Download it to test\?/,
      ),
    ).toBeInTheDocument()
    expect(download).not.toHaveBeenCalled()
    expect(tryIt).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('last test')).toHaveTextContent('none')

    await user.click(screen.getByRole('button', { name: 'Download' }))

    await waitFor(() => expect(tryIt).toHaveBeenCalledTimes(2))
    expect(download).toHaveBeenCalledWith({
      record_ids: ['r1'],
      shas: [away.sha256],
      place: 'server',
    })
    expect(tryIt.mock.calls[1][0]).toMatchObject({ content: 'v1', step: 'a' })
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Download' })).toBeNull(),
    )
  })

  it('says why when the server hasn’t got it either, and doesn’t test', async () => {
    tryIt.mockResolvedValue(notHere)
    download.mockResolvedValue({
      fetched: 0,
      listed: 0,
      absent: 1,
      absent_where: [
        { reason: 'It isn’t on the server yet.', fix: '', files: 1 },
      ],
    })
    const user = userEvent.setup()
    show()
    const test = await screen.findByRole('button', { name: /^Test$/ })
    await waitFor(() => expect(test).toBeEnabled())
    await user.click(test)
    await user.click(await screen.findByRole('button', { name: 'Download' }))

    expect(
      await screen.findByText(/It isn’t on the server yet\./),
    ).toBeInTheDocument()
    expect(tryIt).toHaveBeenCalledTimes(1)
  })
})
