import { useEffect, useRef } from 'react'
import { focusedElement } from '../../utils/host'
import { IconButton } from './IconButton'
import { Select } from './Select'
import { ChevronLeft, ChevronRight } from './icons'

export const DEFAULT_PAGE_SIZES = [25, 50, 100]

interface PaginationProps {
  page: number
  pageSize: number
  total: number
  onPage: (page: number) => void
  /** Changing the size also returns to the first page, so this must do both in
   * ONE update. Calling `onPage(0)` as well would be a second update in the same
   * event, and with the address as state the second overwrites the first (the
   * router's functional setter is not queued): the size would be lost. */
  onPageSize: (pageSize: number) => void
  pageSizes?: number[]
}

export function Pagination({
  page,
  pageSize,
  total,
  onPage,
  onPageSize,
  pageSizes = DEFAULT_PAGE_SIZES,
}: PaginationProps) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize))
  const from = total === 0 ? 0 : page * pageSize + 1
  const to = Math.min((page + 1) * pageSize, total)
  // An address from when there were more (or a list that has since shrunk).
  const past = total > 0 && from > total

  // On the first and last page the arrow just used is switched off and loses
  // the focus: give it to the other one, not to the page.
  const arrows = useRef<HTMLDivElement>(null)
  const used = useRef(false)
  useEffect(() => {
    if (!used.current) return
    used.current = false
    const at = focusedElement()
    if (!at || at === document.body)
      arrows.current
        ?.querySelector<HTMLElement>('button:not([disabled])')
        ?.focus()
  }, [page])
  const go = (next: number) => {
    used.current = true
    onPage(next)
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 mt-4 text-sm text-fg-muted">
      <span aria-live="polite">
        {total === 0
          ? 'No results'
          : past
            ? `Nothing on this page (${total} in all)`
            : `${from}–${to} of ${total}`}
      </span>
      <div className="flex items-center gap-3">
        <label className="flex items-center gap-2 text-xs">
          Rows
          <Select
            size="sm"
            value={pageSize}
            onChange={(e) => onPageSize(Number(e.target.value))}
          >
            {/* One given in the address is shown too, not another. */}
            {(pageSizes.includes(pageSize)
              ? pageSizes
              : [pageSize, ...pageSizes]
            ).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </Select>
        </label>
        <div ref={arrows} className="flex items-center gap-1">
          <IconButton
            icon={ChevronLeft}
            aria-label="Previous page"
            onClick={() => go(Math.min(page, totalPages) - 1)}
            disabled={page === 0}
          />
          <span className="px-2 text-xs">
            {page + 1} / {totalPages}
          </span>
          <IconButton
            icon={ChevronRight}
            aria-label="Next page"
            onClick={() => go(page + 1)}
            disabled={page >= totalPages - 1}
          />
        </div>
      </div>
    </div>
  )
}
