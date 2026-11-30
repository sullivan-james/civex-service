import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import StepEnvironment from './StepEnvironment'

describe('StepEnvironment', () => {
  it('folds the facts under Environment', () => {
    render(
      <StepEnvironment
        environment={{ where: 'this machine', python: '3.12' }}
      />,
    )
    expect(screen.getByText('Environment')).toBeInTheDocument()
  })
  it('shows nothing without facts', () => {
    const { container } = render(<StepEnvironment environment={{}} />)
    expect(container).toBeEmptyDOMElement()
  })
})
