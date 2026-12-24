import { useState } from 'react'
import type { VolumeStats } from '../../../api/store'
import { useUpdateVolume } from '../../../hooks/useStore'
import { errorMessage } from '../../../lib/errors'
import { driveName } from '../../../utils/volumes'
import { FormDialog, Field, Input } from '../../ui'

/** Rename a drive. Only what it is called changes: its files, and everything
 * that refers to it, stay as they are. */
export function RenameVolumeModal({
  vol,
  onClose,
}: {
  vol: VolumeStats
  onClose: () => void
}) {
  const updateVolume = useUpdateVolume()
  const [label, setLabel] = useState(driveName(vol))
  const clean = label.trim()
  const canSave =
    clean !== '' && clean !== driveName(vol) && !updateVolume.isPending

  function save() {
    updateVolume.mutate(
      { name: vol.name, body: { label: clean } },
      { onSuccess: onClose },
    )
  }

  return (
    <FormDialog
      title="Rename drive"
      onClose={onClose}
      busy={updateVolume.isPending}
      action={{
        label: updateVolume.isPending ? 'Saving…' : 'Rename',
        disabled: !canSave,
        onClick: save,
      }}
    >
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (canSave) save()
        }}
      >
        <Field
          label="Name"
          info="Only the name changes. Its files stay where they are."
        >
          <Input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            maxLength={100}
            autoFocus
          />
        </Field>
        {updateVolume.isError && (
          <p
            role="alert"
            className="rounded-md border border-danger-muted bg-danger-subtle px-3 py-2 text-xs text-danger"
          >
            {errorMessage(updateVolume.error)}
          </p>
        )}
      </form>
    </FormDialog>
  )
}
