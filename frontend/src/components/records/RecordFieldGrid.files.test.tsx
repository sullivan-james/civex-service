import { describe, it, expect, vi, beforeEach } from 'vitest'
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ComponentProps } from 'react'
import { RecordFieldGrid } from './RecordFieldGrid'
import { UploadPanel } from '../uploads/UploadPanel'
import { resetUploads } from '../../uploads/uploadStore'
import { filesApi, type FileRef } from '../../api/files'
import { ApiError } from '../../api/client'
import type { CivexRecord, FileSaver } from '../../api/records'
import type { Field } from '../../api/schemas'

vi.mock('../../api/files', async (original) => ({
  ...(await original<typeof import('../../api/files')>()),
  filesApi: { uploadBatch: vi.fn() },
}))

const ref = (name: string, sha: string) => ({
  volume: 'default',
  sha256: sha,
  filename: name,
  size: 2048,
})

function fileField(type: 'file' | 'file_list', restrictions = {}): Field {
  return {
    id: 'f',
    name: 'clip',
    label: 'Clip',
    type,
    required: false,
    restrictions,
    default: null,
    position: 0,
  } as unknown as Field
}

function renderGrid(
  type: 'file' | 'file_list',
  data: Record<string, unknown>,
  restrictions = {},
  extra: Partial<ComponentProps<typeof RecordFieldGrid>> = {},
) {
  const onSave = vi.fn()
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter>
        <UploadPanel />
        <RecordFieldGrid
          fields={[fileField(type, restrictions)]}
          data={data}
          onSave={onSave}
          {...extra}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return onSave
}

function pick(name: string, mime = 'audio/wav', size = 1) {
  const input = screen.getByLabelText('Add Clip') as HTMLInputElement
  // The picker's own `accept` filter is bypassed: a user can still drag a
  // non-matching file in, which is what the up-front check is for.
  return userEvent
    .setup({ applyAccept: false })
    .upload(input, new File([new Uint8Array(size)], name, { type: mime }))
}

const upload = vi.mocked(filesApi.uploadBatch)
/** What civex answers when every file of a batch went in. */
const stored = (...files: FileRef[]) => ({ files, stopped: null })

beforeEach(() => {
  upload.mockReset()
  resetUploads()
})

describe('attaching files to a record', () => {
  it('attaches as soon as the file is chosen, with nothing to approve', async () => {
    upload.mockResolvedValue(stored(ref('a.wav', 'aa')))
    const onSave = renderGrid('file', {})

    await pick('a.wav')

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        'clip',
        ref('a.wav', 'aa'),
        undefined,
      ),
    )
    expect(screen.queryByText(/approval/i)).toBeNull()
    expect(screen.queryByRole('button', { name: /Approve/ })).toBeNull()
  })

  it('adds a batch to a file_list alongside what is already there', async () => {
    upload.mockResolvedValueOnce(stored(ref('b.wav', 'bb'), ref('c.wav', 'cc')))
    const onSave = renderGrid('file_list', { clip: [ref('a.wav', 'aa')] })

    await userEvent.upload(screen.getByLabelText('Add Clip'), [
      new File(['x'], 'b.wav', { type: 'audio/wav' }),
      new File(['y'], 'c.wav', { type: 'audio/wav' }),
    ])

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        'clip',
        [ref('a.wav', 'aa'), ref('b.wav', 'bb'), ref('c.wav', 'cc')],
        [ref('a.wav', 'aa')],
      ),
    )
  })

  it('takes a file dropped onto the field', async () => {
    upload.mockResolvedValue(stored(ref('dropped.wav', 'dd')))
    const onSave = renderGrid('file', {})
    const zone = screen.getByLabelText('Add Clip').closest('label')!

    fireEvent.drop(zone, {
      dataTransfer: {
        files: [new File(['x'], 'dropped.wav', { type: 'audio/wav' })],
      },
    })

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        'clip',
        ref('dropped.wav', 'dd'),
        undefined,
      ),
    )
  })

  it('refuses a file the field does not accept, before uploading anything', async () => {
    const onSave = renderGrid('file', {}, { accept: 'audio/*' })

    await pick('notes.pdf', 'application/pdf')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'notes.pdf: Type not accepted here (accepted: audio/*)',
    )
    expect(upload).not.toHaveBeenCalled()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('refuses a file over the size limit, before uploading anything', async () => {
    const onSave = renderGrid('file', {}, { max_size: 10 })

    await pick('big.wav', 'audio/wav', 100)

    expect(await screen.findByRole('alert')).toHaveTextContent(/Too large/)
    expect(upload).not.toHaveBeenCalled()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('shows what went wrong when the upload fails, and saves nothing', async () => {
    upload.mockRejectedValue(new Error('No space left on the drive'))
    const onSave = renderGrid('file', {})

    await pick('a.wav')

    expect(
      await screen.findByText('No space left on the drive'),
    ).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('saves the files added before one failed, and offers the rest', async () => {
    const user = userEvent.setup()
    upload.mockResolvedValueOnce({
      files: [ref('a.wav', 'aa')],
      stopped: { index: 1, message: 'No space left on the drive' },
    })
    const onSave = renderGrid('file_list', {})

    await user.upload(screen.getByLabelText('Add Clip'), [
      new File(['a'], 'a.wav'),
      new File(['b'], 'b.wav'),
      new File(['c'], 'c.wav'),
    ])

    const panel = await screen.findByRole('region', {
      name: 'Files being added',
    })
    expect(await within(panel).findByText('2 files not added')).toBeVisible()
    expect(within(panel).getByText('No space left on the drive')).toBeVisible()
    expect(within(panel).getByText('Added')).toBeVisible()
    expect(onSave).toHaveBeenCalledWith('clip', [ref('a.wav', 'aa')], undefined)

    upload.mockImplementation(async (files) =>
      stored(...files.map((f) => ref(f.name, f.name))),
    )
    await user.click(within(panel).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2))
    expect(upload.mock.calls[1][0].map((f) => f.name)).toEqual([
      'b.wav',
      'c.wav',
    ])
  })
})

describe('saving the record with each file (a record page)', () => {
  const saved = (data: Record<string, unknown>) =>
    ({ id: 'r1', data }) as unknown as CivexRecord

  it('stores the file and the record as one request, and saves nothing itself', async () => {
    const fileSaver = vi.fn<FileSaver>(async (field, file, onProgress) => {
      onProgress({ loaded: file.size, total: file.size, saving: true })
      return saved({ [field.name]: ref(file.name, 'aa') })
    })
    const onSave = renderGrid('file', {}, {}, { fileSaver })

    await pick('a.wav')

    await waitFor(() => expect(fileSaver).toHaveBeenCalledTimes(1))
    expect(fileSaver.mock.calls[0][0].name).toBe('clip')
    expect(fileSaver.mock.calls[0][1].name).toBe('a.wav')
    // The record came back saved: nothing to save again, no upload of its own.
    expect(onSave).not.toHaveBeenCalled()
    expect(upload).not.toHaveBeenCalled()
  })

  it('says a refused save was not added, in the field, and changes nothing', async () => {
    const fileSaver = vi.fn<FileSaver>(async () => {
      throw new ApiError(
        "Field 'clip': 'a.wav' type '.wav' not allowed — accepted: .csv",
        422,
      )
    })
    const onSave = renderGrid('file', {}, {}, { fileSaver })

    await pick('a.wav')

    expect(await screen.findByText('1 file not added')).toBeVisible()
    expect(
      screen.getByText(/'a.wav' isn't an accepted file type/),
    ).toBeVisible()
    expect(onSave).not.toHaveBeenCalled()
    expect(screen.getByText('Add file')).toBeInTheDocument()
  })

  it('appends to a list, each file one request, and stops at the first refused', async () => {
    const user = userEvent.setup()
    const fileSaver = vi.fn<FileSaver>(async (field, file) => {
      if (file.name === 'b.wav')
        throw new ApiError(
          "Field 'clip': file size 1 bytes exceeds max_size 0",
          422,
        )
      return saved({ [field.name]: [ref(file.name, file.name)] })
    })
    const onSave = renderGrid('file_list', {}, {}, { fileSaver })

    await user.upload(screen.getByLabelText('Add Clip'), [
      new File(['a'], 'a.wav'),
      new File(['b'], 'b.wav'),
      new File(['c'], 'c.wav'),
    ])

    expect(await screen.findByText('2 files not added')).toBeVisible()
    expect(fileSaver).toHaveBeenCalledTimes(2)
    expect(onSave).not.toHaveBeenCalled()
  })
})

describe('holding files for a record that does not exist yet', () => {
  it('keeps the chosen file in the field, stores nothing, and lets it go', async () => {
    const user = userEvent.setup()
    const onSave = renderGrid('file', {}, {}, { holdFiles: true })

    await pick('a.wav')

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    const held = onSave.mock.calls[0][1]
    expect(held).toMatchObject({ pending: true, filename: 'a.wav', size: 1 })
    expect(held.file).toBeInstanceOf(File)
    expect(upload).not.toHaveBeenCalled()

    // Shown by name, marked as not added, removable without a question.
    renderGrid('file', { clip: held }, {}, { holdFiles: true })
    expect(screen.getByText('not added yet')).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: 'Remove a.wav' })[0])
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('removing and replacing files', () => {
  it('asks before removing a file, and keeps it if you say no', async () => {
    const user = userEvent.setup()
    const onSave = renderGrid('file', { clip: ref('a.wav', 'aa') })

    await user.click(screen.getByRole('button', { name: 'Remove a.wav' }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/from this record/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(onSave).not.toHaveBeenCalled()
  })

  it('removes the file once confirmed', async () => {
    const user = userEvent.setup()
    const onSave = renderGrid('file', { clip: ref('a.wav', 'aa') })

    await user.click(screen.getByRole('button', { name: 'Remove a.wav' }))
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', {
        name: 'Remove file',
      }),
    )

    expect(onSave).toHaveBeenCalledWith('clip', undefined, ref('a.wav', 'aa'))
  })

  it('removes one file from a list, leaving the others', async () => {
    const user = userEvent.setup()
    const onSave = renderGrid('file_list', {
      clip: [ref('a.wav', 'aa'), ref('b.wav', 'bb')],
    })

    await user.click(screen.getByRole('button', { name: 'Remove a.wav' }))
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', {
        name: 'Remove file',
      }),
    )

    expect(onSave).toHaveBeenCalledWith(
      'clip',
      [ref('b.wav', 'bb')],
      [ref('a.wav', 'aa'), ref('b.wav', 'bb')],
    )
  })

  it('asks before replacing a file, since that removes the current one', async () => {
    upload.mockResolvedValue(stored(ref('new.wav', 'nn')))
    const user = userEvent.setup()
    const onSave = renderGrid('file', { clip: ref('old.wav', 'oo') })

    await pick('new.wav')

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('old.wav')
    expect(dialog).toHaveTextContent('new.wav')
    expect(upload).not.toHaveBeenCalled() // nothing uploaded until you agree
    await user.click(
      within(dialog).getByRole('button', { name: 'Replace file' }),
    )

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        'clip',
        ref('new.wav', 'nn'),
        ref('old.wav', 'oo'),
      ),
    )
  })

  it('leaves the current file alone if you decline to replace it', async () => {
    const user = userEvent.setup()
    const onSave = renderGrid('file', { clip: ref('old.wav', 'oo') })

    await pick('new.wav')
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', {
        name: 'Cancel',
      }),
    )

    expect(upload).not.toHaveBeenCalled()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('adds to a list without asking, because nothing is removed', async () => {
    upload.mockResolvedValue(stored(ref('b.wav', 'bb')))
    const onSave = renderGrid('file_list', { clip: [ref('a.wav', 'aa')] })

    await pick('b.wav')

    await waitFor(() => expect(onSave).toHaveBeenCalled())
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('upload progress', () => {
  it('shows live progress while uploading, and the server saving at the end', async () => {
    let report!: Parameters<typeof filesApi.uploadBatch>[1]
    let finish!: (r: ReturnType<typeof stored>) => void
    upload.mockImplementation(
      (_files, onProgress) =>
        new Promise((resolve) => {
          report = onProgress
          finish = resolve as typeof finish
        }),
    )
    const onSave = renderGrid('file', {})

    await pick('big.wav', 'audio/wav', 1024)
    expect(await screen.findByText('big.wav')).toBeInTheDocument()
    expect(screen.getByLabelText('Add Clip')).toBeDisabled()

    report?.({ loaded: 512, total: 1024, saving: false })
    expect((await screen.findAllByText(/50%/)).length).toBeGreaterThan(0)

    report?.({ loaded: 1024, total: 1024, saving: true })
    expect(await screen.findByText('Saving to storage…')).toBeInTheDocument()

    finish(stored(ref('big.wav', 'bb')))
    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith(
        'clip',
        ref('big.wav', 'bb'),
        undefined,
      ),
    )
    expect(screen.queryByRole('progressbar', { name: /Adding/ })).toBeNull()
  })

  it('cancelling an upload stops it and saves nothing', async () => {
    upload.mockImplementation(
      (_files, _progress, _collection, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () =>
            reject(new DOMException('cancelled', 'AbortError')),
          )
        }),
    )
    const onSave = renderGrid('file', {})

    await pick('big.wav')
    await userEvent.click(await screen.findByRole('button', { name: 'Stop' }))

    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull(),
    )
    expect(screen.queryByRole('alert')).toBeNull() // not an error: you chose it
    expect(screen.getByLabelText('Add Clip')).toBeEnabled()
    expect(onSave).not.toHaveBeenCalled()
  })
})
