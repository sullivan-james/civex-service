import type { ComponentProps, ReactNode } from 'react'
import { Button } from './Button'
import { Modal, ModalBody, ModalFooter, ModalHeader } from './Modal'

type ButtonProps = ComponentProps<typeof Button>

export interface DialogAction {
  label: ReactNode
  onClick: () => void
  disabled?: boolean
  /** Default `primary`. */
  variant?: ButtonProps['variant']
}

/** The plain dialog: a title, what to read or fill in, then Cancel beside the
 * one thing it does. */
export function FormDialog({
  title,
  size,
  onClose,
  busy = false,
  closable = true,
  className,
  children,
  cancel = 'Cancel',
  cancelVariant,
  extra,
  action,
}: {
  title: ReactNode
  size?: ComponentProps<typeof Modal>['size']
  onClose: () => void
  /** At work: Escape, the backdrop, the × and Cancel wait for it. */
  busy?: boolean
  /** Whether the header has its ×. */
  closable?: boolean
  /** For the body. */
  className?: string
  children: ReactNode
  cancel?: ReactNode
  cancelVariant?: ButtonProps['variant']
  /** Buttons between Cancel and the action. */
  extra?: ReactNode
  /** The button that does it; none when there is nothing to do. */
  action?: DialogAction | false | null
}) {
  return (
    <Modal onClose={onClose} size={size} dismissible={!busy}>
      <ModalHeader onClose={closable && !busy ? onClose : undefined}>
        {title}
      </ModalHeader>
      <ModalBody className={className}>{children}</ModalBody>
      <ModalFooter>
        <Button variant={cancelVariant} onClick={onClose} disabled={busy}>
          {cancel}
        </Button>
        {extra}
        {action && (
          <Button
            variant={action.variant ?? 'primary'}
            disabled={action.disabled}
            onClick={action.onClick}
          >
            {action.label}
          </Button>
        )}
      </ModalFooter>
    </Modal>
  )
}
