import { forwardRef } from 'react'
import {
  controlBase,
  controlBorder,
  controlSizes,
  type ControlSize,
} from './controlStyles'

export interface InputProps extends Omit<
  React.InputHTMLAttributes<HTMLInputElement>,
  'size'
> {
  size?: ControlSize
  invalid?: boolean
  /** Told the text itself on each change, in place of `onChange`. */
  onValue?: (value: string) => void
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { size = 'md', invalid = false, className = '', onValue, ...props },
  ref,
) {
  return (
    <input
      ref={ref}
      className={`${controlBase} ${controlSizes[size]} ${controlBorder(invalid)} ${className}`}
      {...props}
      onChange={onValue ? (e) => onValue(e.target.value) : props.onChange}
    />
  )
})
