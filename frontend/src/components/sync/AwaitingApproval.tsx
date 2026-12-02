import type { ReactNode } from 'react'
import type { RemoteStatus } from '../../api/remote'
import { useApprovalPage } from '../../hooks/useApprovalPage'
import { useCancelConnect } from '../../hooks/useRemote'
import { errorMessage } from '../../lib/errors'
import { formatTime } from '../../utils/dates'
import { Button, Card, Spinner } from '../ui'

type Waiting = NonNullable<RemoteStatus['awaiting_approval']>

/** Stops the connect under way. */
export function CancelConnect({ onDone }: { onDone?: () => void }) {
  const cancel = useCancelConnect()
  return (
    <>
      <Button
        size="sm"
        disabled={cancel.isPending}
        onClick={() => cancel.mutate(undefined, { onSuccess: onDone })}
      >
        Cancel
      </Button>
      {cancel.error && (
        <p role="alert" className="text-xs text-danger">
          {errorMessage(cancel.error)}
        </p>
      )}
    </>
  )
}

/** This computer has asked to join and waits for a person to let it in. With
 * a sign-in page, it is opened and offered, with the code to check there;
 * without one, `children` say where to approve the code. */
export function AwaitingApproval({
  title,
  waiting,
  address,
  onCancelled,
  children,
}: {
  title: string
  waiting: Waiting
  /** What is being joined; defaults to the address the status names. */
  address?: string | null
  onCancelled?: () => void
  children: ReactNode
}) {
  const page = useApprovalPage(
    waiting.verify_url,
    waiting.code,
    address ?? waiting.address,
  )
  const until = formatTime(waiting.expires_at * 1000, { seconds: false })
  return (
    <Card title={title}>
      {page ? (
        <>
          <p className="text-sm">
            Check that the sign-in page shows this code:
          </p>
          <p className="my-3 font-mono text-2xl tracking-wider">
            {waiting.code}
          </p>
        </>
      ) : (
        children
      )}
      <div className="mt-2 flex flex-wrap items-center gap-3">
        {page && (
          <Button
            size="sm"
            variant="primary"
            href={page}
            target="_blank"
            rel="noreferrer"
          >
            Open the sign-in page
          </Button>
        )}
        <CancelConnect onDone={onCancelled} />
        <Spinner />
        <span className="text-xs text-fg-muted">
          It carries on by itself once approved. The code works until {until}.
        </span>
      </div>
    </Card>
  )
}
