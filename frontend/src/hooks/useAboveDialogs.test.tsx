import { useRef } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { render } from '@testing-library/react'
import { useAboveDialogs } from './useAboveDialogs'

function Box({ newest }: { newest?: number }) {
  const ref = useRef<HTMLDivElement>(null)
  useAboveDialogs(ref, newest)
  return <div ref={ref} />
}

const proto = HTMLElement.prototype as unknown as Record<string, unknown>
afterEach(() => {
  delete proto.showPopover
  delete proto.hidePopover
  vi.restoreAllMocks()
})

it('is shown again for a new message only while a dialog is open', () => {
  let open = false
  let modal = false
  const show = vi.fn(() => void (open = true))
  proto.showPopover = show
  proto.hidePopover = () => void (open = false)
  vi.spyOn(Element.prototype, 'matches').mockImplementation(() => open)
  vi.spyOn(document, 'querySelector').mockImplementation(() =>
    modal ? document.body : null,
  )
  const { rerender } = render(<Box />)
  expect(show).toHaveBeenCalledTimes(1)
  rerender(<Box newest={1} />)
  expect(show).toHaveBeenCalledTimes(1)
  modal = true
  rerender(<Box newest={2} />)
  expect(show).toHaveBeenCalledTimes(2)
})
