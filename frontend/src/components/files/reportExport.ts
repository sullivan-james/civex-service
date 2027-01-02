import { countOf } from '../../lib/utils'
import type { FileExportResult } from '../../api/fileAccess'

/** The one place that says what an export did, for any way of starting one:
 * how many files, where, how to change them when they can't be saved over (a
 * linked file is the stored file itself, so it is read-only), and what was left
 * out. */
export function reportExport(
  toast: {
    success: (m: string, o?: { duration?: number; action?: Action }) => void
    error: (m: string) => void
  },
  result: FileExportResult,
) {
  const fileCount = result.copied + result.linked + result.unchanged
  const made = [
    fileCount > 0 || result.tables === 0 ? countOf(fileCount, 'file') : null,
    result.tables > 0 ? countOf(result.tables, 'table') : null,
  ]
    .filter(Boolean)
    .join(' and ')
  if (result.missing.length > 0)
    toast.error(
      `${countOf(result.missing.length, 'file')} left out; the folder's MISSING.txt lists them.`,
    )
  const where =
    result.location && result.location !== 'project'
      ? ` on ${result.location}`
      : ''
  // How the folder was made (links, copies) is civex's business; what matters
  // is that the linked files can be opened but not saved over.
  const warning =
    result.linked > 0
      ? ' To change these files, edit them in civex or put them on a drive.'
      : ''
  if (result.opened) {
    toast.success(`Opened a folder of ${made}${where}.${warning}`, {
      duration: warning ? 12000 : undefined,
    })
  } else {
    toast.success(
      `A folder of ${made} is ready${where} at ${result.dest}.${warning}`,
      {
        duration: 15000,
        action: {
          label: 'Copy path',
          // There is no clipboard on a page not served securely, and a
          // browser may refuse: say so, with the path to copy by hand.
          onClick: () => {
            const failed = () =>
              toast.error(`Couldn’t copy. The folder is at ${result.dest}`)
            if (!navigator.clipboard) return failed()
            navigator.clipboard.writeText(result.dest).catch(failed)
          },
        },
      },
    )
  }
}

type Action = { label: string; onClick: () => void }
