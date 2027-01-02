import { afterEach, describe, expect, it, vi } from 'vitest'
import type { FileExportResult } from '../../api/fileAccess'
import { reportExport } from './reportExport'
import { exported } from './testSupport'

afterEach(() => vi.unstubAllGlobals())

type Options = { action?: { label: string; onClick: () => void } }

function report(clipboard: unknown) {
  vi.stubGlobal('navigator', { clipboard })
  const toast = { success: vi.fn(), error: vi.fn() }
  reportExport(
    toast,
    exported({ opened: false }) as unknown as FileExportResult,
  )
  const copy = (toast.success.mock.calls[0][1] as Options).action!
  expect(copy.label).toBe('Copy path')
  return { toast, copy }
}

describe('Copy path, on a folder that was not opened', () => {
  it('copies where the folder is', async () => {
    const writeText = vi.fn(() => Promise.resolve())
    const { toast, copy } = report({ writeText })

    copy.onClick()
    await Promise.resolve()

    expect(writeText).toHaveBeenCalledWith('/proj/_civex/exports/hb-selection')
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('says so, with the path, when the browser refuses', async () => {
    const { toast, copy } = report({
      writeText: () => Promise.reject(new Error('denied')),
    })

    copy.onClick()

    await vi.waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Couldn’t copy. The folder is at /proj/_civex/exports/hb-selection',
      ),
    )
  })

  it('says so where there is no clipboard at all', () => {
    const { toast, copy } = report(undefined)

    copy.onClick()

    expect(toast.error).toHaveBeenCalledWith(
      'Couldn’t copy. The folder is at /proj/_civex/exports/hb-selection',
    )
  })
})
