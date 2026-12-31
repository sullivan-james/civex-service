import { useRef, type KeyboardEvent, type ReactNode } from 'react'

export interface SegmentOption<T extends string> {
  value: T
  label: ReactNode
  /** Why it can't be chosen here (shown on hover); it stays in place,
   * switched off. */
  disabled?: string
}

/** A short single-choice switch (AND / OR, Light / Dark / System). Every
 * segment is a full-height button; the choice is announced as a radio group,
 * and works as one: one stop for Tab, the arrow keys choose. */
export function SegmentedControl<T extends string>({
  label,
  options,
  value,
  onChange,
  size = 'md',
}: {
  label: string
  options: SegmentOption<T>[]
  value: T
  onChange: (next: T) => void
  size?: 'sm' | 'md'
}) {
  const groupRef = useRef<HTMLDivElement>(null)
  // The chosen one takes the Tab stop, else the first that can be chosen.
  const stop =
    options.find((o) => o.value === value && !o.disabled) ??
    options.find((o) => !o.disabled)

  function onKeyDown(e: KeyboardEvent, index: number) {
    const step =
      e.key === 'ArrowRight' || e.key === 'ArrowDown'
        ? 1
        : e.key === 'ArrowLeft' || e.key === 'ArrowUp'
          ? -1
          : 0
    if (!step) return
    e.preventDefault()
    let next = index
    do {
      next = (next + step + options.length) % options.length
    } while (options[next].disabled && next !== index)
    if (next === index) return
    const radios =
      groupRef.current?.querySelectorAll<HTMLElement>('[role="radio"]')
    radios?.[next]?.focus()
    onChange(options[next].value)
  }

  return (
    <div
      ref={groupRef}
      role="radiogroup"
      aria-label={label}
      className="inline-flex max-w-full overflow-x-auto rounded-md border border-border"
    >
      {options.map((opt, i) => {
        const selected = opt.value === value
        return (
          <button
            key={opt.value}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={opt === stop ? 0 : -1}
            onKeyDown={(e) => onKeyDown(e, i)}
            disabled={!!opt.disabled}
            title={opt.disabled}
            onClick={() => onChange(opt.value)}
            className={`${size === 'sm' ? 'h-8' : 'h-9'} shrink-0 cursor-pointer whitespace-nowrap px-3 disabled:cursor-not-allowed disabled:opacity-50 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent ${
              i > 0 ? 'border-l border-border' : ''
            } ${
              selected
                ? 'bg-accent text-fg-on-emphasis'
                : 'bg-canvas text-fg-muted hover:bg-canvas-subtle hover:text-fg'
            }`}
          >
            {opt.label}
          </button>
        )
      })}
    </div>
  )
}
