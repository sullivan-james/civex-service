import { useState } from 'react'
import type { PublishResult } from '../../api/remote'
import { useLibraryActions } from '../../hooks/useRemote'
import { FormDialog, Problem } from '../ui'

/** Publish a workflow from this project to the library, with the files of its
 * own folder. */
export function PublishDialog({
  stem,
  name,
  sharedVersion,
  onClose,
}: {
  stem: string
  name: string
  /** The newest version in the library, if it is there already. */
  sharedVersion: number | null
  onClose: () => void
}) {
  const { publish } = useLibraryActions()
  const [sent, setSent] = useState<PublishResult | null>(null)

  return (
    <FormDialog
      title={<>Publish {name}</>}
      size="md"
      onClose={onClose}
      busy={publish.isPending}
      className="space-y-4 text-sm"
      cancel={sent ? 'Close' : 'Cancel'}
      action={
        !sent && {
          label: publish.isPending ? 'Publishing…' : 'Publish',
          disabled: publish.isPending,
          onClick: () =>
            publish.mutate(
              { kind: 'workflow', name: stem },
              { onSuccess: setSent },
            ),
        }
      }
    >
      {!sent && (
        <>
          <p>
            {sharedVersion
              ? `The library has v${sharedVersion}. What is here becomes the next version; computers that installed an earlier one keep it until someone there updates.`
              : 'Others can then install it from the library. It reaches no other computer by itself.'}
          </p>
        </>
      )}
      <Problem of={publish.error} className="" />
      {sent && (
        <div role="status" className="space-y-2">
          <p className="text-success">
            Published{' '}
            {sent.items.map((i) => `${i.filename} (v${i.version})`).join(', ')}.
          </p>
          {sent.warnings.map((w) => (
            <p key={w} className="text-attention">
              {w}
            </p>
          ))}
        </div>
      )}
    </FormDialog>
  )
}
