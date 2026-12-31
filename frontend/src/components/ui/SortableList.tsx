import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'
import { focusedElement } from '../../utils/host'
import { IconButton } from './IconButton'
import { ChevronDown, ChevronUp, GripVertical } from './icons'

export interface SortableListProps<T> {
  items: T[]
  getKey: (item: T) => string
  /** Plain-text name of an item, used for the move buttons and the screen
   * reader announcement. */
  getLabel: (item: T) => string
  /** Called with the new order (not a diff). The parent persists it. */
  onReorder: (next: T[], moved: T, toIndex: number) => void
  renderItem: (item: T, index: number) => ReactNode
  /** Up/down buttons are for touch and precise nudging; show them on every row
   * (`always`), only the rows `showMoveButtons` picks, or never. */
  moveButtons?: 'always' | 'never' | ((item: T) => boolean)
  disabled?: boolean
  /** Accessible name for the list. */
  label: string
  /** Per-row class, e.g. to highlight the selected row. */
  rowClassName?: (item: T) => string
}

/** The one reorderable list: drag by the grip or the row, Alt/Cmd+Arrow on a
 * focused row, or the move buttons. Announces every move to screen readers. */
export function SortableList<T>({
  items,
  getKey,
  getLabel,
  onReorder,
  renderItem,
  moveButtons = 'never',
  disabled = false,
  label,
  rowClassName,
}: SortableListProps<T>) {
  const [dragFrom, setDragFrom] = useState<number | null>(null)
  const [dragOver, setDragOver] = useState<number | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const listRef = useRef<HTMLUListElement>(null)
  // Where the last one moved by its button went, until the focus is seen to.
  const moved = useRef<{ key: string; to: number } | null>(null)

  // Moved to an end of the list, the button that did it is switched off and
  // loses the focus: give it to the row's other one, not to the page.
  useEffect(() => {
    if (!moved.current || disabled) return
    const { key, to } = moved.current
    if (!items[to] || getKey(items[to]) !== key) return // not there yet
    moved.current = null
    const at = focusedElement()
    if (!at || at === document.body)
      listRef.current?.children[to]
        ?.querySelector<HTMLElement>('[data-move] button:not([disabled])')
        ?.focus()
  })

  function moveByButton(item: T, from: number, to: number) {
    moved.current = { key: getKey(item), to }
    move(from, to)
  }

  function move(from: number, to: number) {
    if (disabled || to < 0 || to >= items.length || from === to) return
    const next = [...items]
    const [item] = next.splice(from, 1)
    next.splice(to, 0, item)
    onReorder(next, item, to)
    setAnnouncement(
      `${getLabel(item)} moved to position ${to + 1} of ${next.length}.`,
    )
  }

  function onKeyDown(e: KeyboardEvent, index: number) {
    if (!(e.altKey || e.metaKey)) return
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      move(index, index - 1)
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      move(index, index + 1)
    }
  }

  function endDrag() {
    setDragFrom(null)
    setDragOver(null)
  }

  const showButtons = (item: T) =>
    moveButtons === 'always' ||
    (typeof moveButtons === 'function' && moveButtons(item))

  return (
    <>
      <ul ref={listRef} aria-label={label} className="divide-y divide-border">
        {items.map((item, index) => (
          <li
            key={getKey(item)}
            draggable={!disabled}
            onKeyDown={(e) => onKeyDown(e, index)}
            onDragStart={() => setDragFrom(index)}
            onDragEnd={endDrag}
            onDragOver={(e) => {
              if (dragFrom === null) return
              e.preventDefault()
              setDragOver(index)
            }}
            onDrop={(e) => {
              e.preventDefault() // a dragged link would be followed
              if (dragFrom !== null) move(dragFrom, index)
              endDrag()
            }}
            className={`flex items-stretch ${rowClassName?.(item) ?? ''} ${
              dragOver === index && dragFrom !== index
                ? 'bg-accent-subtle'
                : dragFrom === index
                  ? 'opacity-50'
                  : ''
            }`}
          >
            {!disabled && (
              <span
                aria-hidden="true"
                className="flex w-8 shrink-0 cursor-grab items-center justify-center text-fg-subtle hover:text-fg-muted active:cursor-grabbing"
              >
                <GripVertical size={16} />
              </span>
            )}
            <div className="min-w-0 flex-1">{renderItem(item, index)}</div>
            {showButtons(item) && (
              <span data-move className="flex shrink-0 items-center pr-1">
                <IconButton
                  icon={ChevronUp}
                  aria-label={`Move ${getLabel(item)} up`}
                  variant="subtle"
                  disabled={disabled || index === 0}
                  onClick={() => moveByButton(item, index, index - 1)}
                />
                <IconButton
                  icon={ChevronDown}
                  aria-label={`Move ${getLabel(item)} down`}
                  variant="subtle"
                  disabled={disabled || index === items.length - 1}
                  onClick={() => moveByButton(item, index, index + 1)}
                />
              </span>
            )}
          </li>
        ))}
      </ul>
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </>
  )
}
