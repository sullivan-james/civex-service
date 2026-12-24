import { forwardRef } from 'react'
import {
  controlBase,
  controlBorder,
  controlSizes,
  type ControlSize,
} from './controlStyles'

export interface SelectProps extends Omit<
  React.SelectHTMLAttributes<HTMLSelectElement>,
  'size'
> {
  size?: ControlSize
  invalid?: boolean
  /** Told the text itself on each change, in place of `onChange`. */
  onValue?: (value: string) => void
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(
  function Select(
    { size = 'md', invalid = false, className = '', onValue, ...props },
    ref,
  ) {
    return (
      <select
        ref={ref}
        className={`${controlBase} ${controlSizes[size]} ${controlBorder(invalid)} cursor-pointer ${className}`}
        {...props}
        onChange={onValue ? (e) => onValue(e.target.value) : props.onChange}
      />
    )
  },
)
