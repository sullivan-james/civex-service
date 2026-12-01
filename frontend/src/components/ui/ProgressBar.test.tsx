import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { ProgressBar } from './ProgressBar'

const stages = [
  { label: 'Finding', start: 0, end: 0.25, state: 'done' as const },
  { label: 'Counting', start: 0.25, end: 0.5, state: 'current' as const },
  { label: 'Writing', start: 0.5, end: 1, state: 'next' as const },
]

describe('one bar for an action', () => {
  it('marks where each stage ends and shimmers only the waiting stage', () => {
    const { container, getByRole } = render(
      <ProgressBar fraction={0.3} label="Deleting" stages={stages} waiting />,
    )
    const bar = getByRole('progressbar')
    expect(bar.getAttribute('aria-valuenow')).toBe('30')
    expect(bar.getAttribute('aria-valuetext')).toBe('Counting, 30%')
    const ticks = container.querySelectorAll('[data-part="checkpoint"]')
    expect([...ticks].map((t) => (t as HTMLElement).style.left)).toEqual([
      '25%',
      '50%',
    ])
    const shimmer = container.querySelector(
      '[data-part="waiting"]',
    ) as HTMLElement
    expect(shimmer.style.left).toBe('30%')
    expect(shimmer.style.width).toBe('20%')
  })

  it('does not shimmer a stage that counts', () => {
    const { container } = render(
      <ProgressBar fraction={0.4} label="Deleting" stages={stages} />,
    )
    expect(container.querySelector('[data-part="waiting"]')).toBeNull()
  })
})
