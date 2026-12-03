import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import RunStats from './RunStats'
import type { RunStats as Stats } from '../../pages/runSummary'

const empty: Stats = {
  minutes: null,
  phases: null,
  perMinute: null,
  slowest: null,
  memory: null,
  cpu: null,
}

describe('RunStats', () => {
  it('shows nothing for a finished run with no figures', () => {
    const { container } = render(<RunStats stats={empty} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows every cell with a dash while the run goes on', () => {
    render(<RunStats stats={empty} live />)
    expect(screen.getByLabelText('Figures')).toBeInTheDocument()
    expect(screen.getAllByLabelText('Not known yet').length).toBeGreaterThan(1)
    expect(screen.getByText('Runner time')).toBeInTheDocument()
  })
})
