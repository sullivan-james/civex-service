import { useState, type ReactNode } from 'react'
import type { VolumeStats } from '../../../api/store'
import {
  useAdoptVolume,
  usePlacements,
  useSetQueue,
  useVolumes,
} from '../../../hooks/useStore'
import { ConfirmDialog, useToast } from '../../ui'
import { errorMessage } from '../../../lib/errors'
import { EditVolumeModal } from './EditVolumeModal'
import { RemoveVolumeDialog } from './RemoveVolumeDialog'
import { RenameVolumeModal } from './RenameVolumeModal'
import { driveName } from '../../../utils/volumes'

/** What can be done to a volume (rename, edit, remove, re-recognise a drive, change its
 * place in the write queue), shared by the volume list and a volume's own page
 * so neither has its own copy. `dialogs` must be rendered by the caller. */
export function useVolumeActions(onRemoved?: () => void) {
  const { data: volumes = [] } = useVolumes()
  const { data: placements = [] } = usePlacements()
  const toast = useToast()
  const setQueue = useSetQueue()
  const adopt = useAdoptVolume()
  const [editing, setEditing] = useState<VolumeStats | null>(null)
  const [renaming, setRenaming] = useState<VolumeStats | null>(null)
  const [removing, setRemoving] = useState<VolumeStats | null>(null)
  const [adopting, setAdopting] = useState<VolumeStats | null>(null)

  const queueNames = volumes.filter((v) => v.in_queue).map((v) => v.name)

  // Asked from a menu or by dragging, with no place of its own to say that the
  // order stayed as it was.
  function setQueueOrder(names: string[]) {
    setQueue.mutate(names, {
      onError: (e) =>
        toast.error(`Couldn’t change the write order. ${errorMessage(e)}`),
    })
  }

  function toggleQueue(name: string) {
    setQueueOrder(
      queueNames.includes(name)
        ? queueNames.filter((n) => n !== name)
        : [...queueNames, name],
    )
  }

  const dialogs: ReactNode = (
    <>
      {editing && (
        <EditVolumeModal vol={editing} onClose={() => setEditing(null)} />
      )}
      {renaming && (
        <RenameVolumeModal vol={renaming} onClose={() => setRenaming(null)} />
      )}
      {removing && (
        <RemoveVolumeDialog
          vol={removing}
          homedCount={
            placements.filter((p) => p.volume === removing.name).length
          }
          onRemoved={onRemoved}
          onClose={() => setRemoving(null)}
        />
      )}
      {adopting && (
        <ConfirmDialog
          title={`Treat this drive as “${driveName(adopting)}”?`}
          confirmLabel="Yes, this is the drive"
          isPending={adopt.isPending}
          error={adopt.error}
          body={
            <p className="text-sm text-fg">
              {adopting.reason} If it is the right drive, Civex marks it as{' '}
              {driveName(adopting)}. Nothing else on the drive changes.
            </p>
          }
          onConfirm={() =>
            adopt.mutate(adopting.name, { onSuccess: () => setAdopting(null) })
          }
          onClose={() => {
            adopt.reset()
            setAdopting(null)
          }}
        />
      )}
    </>
  )

  return {
    queueNames,
    setQueueOrder,
    toggleQueue,
    edit: setEditing,
    rename: setRenaming,
    remove: setRemoving,
    adopt: setAdopting,
    dialogs,
  }
}
