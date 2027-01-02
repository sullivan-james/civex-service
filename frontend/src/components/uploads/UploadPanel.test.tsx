import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { UploadPanel } from './UploadPanel'
import { resetUploads, startUpload } from '../../uploads/uploadStore'

const file = (name: string, size: number) =>
  new File([new Uint8Array(size)], name)

beforeEach(() => resetUploads())

describe('UploadPanel', () => {
  it('shows nothing when there are no files', () => {
    const { container } = render(<UploadPanel />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows each file and the whole: share, bytes, speed, time left', () => {
    render(<UploadPanel />)
    let t!: ReturnType<typeof startUpload>
    act(() => {
      t = startUpload(
        [file('a.wav', 4 * 1024 * 1024), file('b.wav', 6 * 1024 * 1024)],
        () => {},
      )
    })
    expect(screen.getByText('Adding 2 files')).toBeVisible()
    expect(screen.getAllByText('Waiting')).toHaveLength(2)
    act(() => t.progress([0, 1], 5 * 1024 * 1024, false))
    expect(screen.getByText(/^50% · 5\.0 MB of 10\.0 MB/)).toBeVisible()
    expect(screen.getByText('100% · 4.0 MB of 4.0 MB')).toBeVisible()
    act(() => t.progress([0, 1], 10 * 1024 * 1024, true))
    expect(screen.getAllByText('Saving to storage…')).toHaveLength(2)
  })

  it('asks before the tab is closed while files are going, and not after', () => {
    render(<UploadPanel />)
    let t!: ReturnType<typeof startUpload>
    act(() => {
      t = startUpload([file('a', 10)], () => {})
    })
    const closing = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(closing)
    expect(closing.defaultPrevented).toBe(true)
    act(() => t.done([0]))
    const after = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(after)
    expect(after.defaultPrevented).toBe(false)
  })

  it('stops what is going', async () => {
    const cancel = vi.fn()
    render(<UploadPanel />)
    act(() => {
      startUpload([file('a', 10)], cancel)
    })
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(cancel).toHaveBeenCalled()
  })

  it('offers to try the failed files again, and clears the list', async () => {
    const user = userEvent.setup()
    const retry = vi.fn()
    render(<UploadPanel />)
    act(() => {
      const t = startUpload([file('a', 1), file('b', 1)], () => {}, retry)
      t.done([0])
      t.stop([1], 'The connection dropped')
    })
    const panel = screen.getByRole('region', { name: 'Files being added' })
    expect(
      within(panel).getByRole('heading', { name: '1 file not added' }),
    ).toBeVisible()
    expect(within(panel).getByText('The connection dropped')).toBeVisible()
    await user.click(within(panel).getByRole('button', { name: 'Try again' }))
    expect(retry).toHaveBeenCalledTimes(1)
    expect(retry.mock.calls[0][0].map((f: File) => f.name)).toEqual(['b'])
    await user.click(within(panel).getByRole('button', { name: 'Clear' }))
    expect(screen.queryByRole('region')).not.toBeInTheDocument()
  })

  it('says aloud that it started and how it ended, not every step', () => {
    render(<UploadPanel />)
    let t!: ReturnType<typeof startUpload>
    act(() => {
      t = startUpload([file('a', 10), file('b', 10)], () => {})
    })
    expect(screen.getByRole('status')).toHaveTextContent('Adding files')
    act(() => t.progress([0, 1], 15, false))
    act(() => t.done([0]))
    expect(screen.getByRole('status')).toHaveTextContent(/^Adding files$/)
    act(() => t.stop([1], 'The connection dropped'))
    expect(screen.getByRole('status')).toHaveTextContent(
      'Finished, 1 file not added',
    )
  })

  it('says a file that will not fit, with no way to retry it', () => {
    render(<UploadPanel />)
    act(() => {
      const t = startUpload([file('big', 5)], () => {}, vi.fn())
      t.refuse(0, 'Does not fit: 1 KB of room left')
    })
    expect(screen.getByText('Does not fit: 1 KB of room left')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
  })
})
