import { forwardRef } from 'react'
import { controlBase, controlBorder, type ControlSize } from './controlStyles'

const sizes: Record<ControlSize, string> = {
  sm: 'px-2.5 py-1.5 text-xs',
  md: 'px-3 py-2 text-sm',
  lg: 'px-4 py-3 text-base',
}

export interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  size?: ControlSize
  invalid?: boolean
  /** Told the text itself on each change, in place of `onChange`. */
  onValue?: (value: string) => void
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(
  function Textarea(
    { size = 'md', invalid = false, className = '', onValue, ...props },
    ref,
  ) {
    return (
      <textarea
        ref={ref}
        className={`${controlBase} ${sizes[size]} ${controlBorder(invalid)} ${className}`}
        {...props}
        onChange={onValue ? (e) => onValue(e.target.value) : props.onChange}
      />
    )
  },
)
