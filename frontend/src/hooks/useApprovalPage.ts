import { useEffect } from 'react'
import { approvalUrl } from '../utils/hubAddress'

// The page last opened, across every place that shows the wait: going from
// the Connect page to Settings opens no second tab.
let opened: string | null = null

/** The sign-in page for `code`, opened once in a new tab. Only a page on the
 * origin of `address` (what is being joined) is used; else null. */
export function useApprovalPage(
  verifyUrl: string | null | undefined,
  code: string | null | undefined,
  address: string | null | undefined,
): string | null {
  const page =
    verifyUrl && code && address ? approvalUrl(verifyUrl, code, address) : null
  useEffect(() => {
    if (page && opened !== page) {
      opened = page
      window.open(page, '_blank', 'noopener')
    }
  }, [page])
  return page
}
