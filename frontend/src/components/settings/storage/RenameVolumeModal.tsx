import { useState } from 'react'
import type { VolumeStats } from '../../../api/store'
import { useUpdateVolume } from '../../../hooks/useStore'
import { errorMessage } from '../../../lib/errors'
import { driveName } from '../../../utils/volumes'
import {
  Button,
  Field,
  Input,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
} from '../../ui'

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
    <Modal onClose={onClose} dismissible={!updateVolume.isPending}>
      <ModalHeader onClose={onClose}>Rename drive</ModalHeader>
      <ModalBody>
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
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose} disabled={updateVolume.isPending}>
          Cancel
        </Button>
        <Button variant="primary" onClick={save} disabled={!canSave}>
          {updateVolume.isPending ? 'Saving…' : 'Rename'}
        </Button>
      </ModalFooter>
    </Modal>
  )
}
