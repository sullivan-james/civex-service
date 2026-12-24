import { FolderField, SpaceLimit } from '../VolumeFields'
import { useState } from 'react'
import type { VolumeStats } from '../../../api/store'
import { useUpdateVolume } from '../../../hooks/useStore'
import { FormDialog, InfoTip } from '../../ui'
import { errorMessage } from '../../../lib/errors'
import { VolumeStatus } from '../../files/Where'
import { FolderPickerModal } from '../FolderPickerModal'
import { driveName } from '../../../utils/volumes'

/** Change a volume's folder or space limit. The folder is only repointed:
 * no files are moved. */
export function EditVolumeModal({
  vol,
  onClose,
}: {
  vol: VolumeStats
  onClose: () => void
}) {
  const updateVolume = useUpdateVolume()
  const [path, setPath] = useState(vol.path)
  const [limitOn, setLimitOn] = useState(vol.allocated_gb != null)
  const [limitGb, setLimitGb] = useState(
    vol.allocated_gb != null ? String(vol.allocated_gb) : '',
  )
  const [picking, setPicking] = useState(false)

  const cleanPath = path.trim().replace(/\\/g, '/')
  const limit = limitOn && limitGb !== '' ? Number(limitGb) : undefined
  const limitInvalid = limitOn && !(limit !== undefined && limit > 0)
  const pathChanged = cleanPath !== vol.path
  const limitChanged = limitOn
    ? limit !== vol.allocated_gb
    : vol.allocated_gb != null
  const canSave =
    cleanPath !== '' &&
    !limitInvalid &&
    (pathChanged || limitChanged) &&
    !updateVolume.isPending

  function save() {
    updateVolume.mutate(
      {
        name: vol.name,
        body: {
          ...(pathChanged ? { path: cleanPath } : {}),
          ...(limitOn && limitChanged ? { allocated_gb: limit } : {}),
          ...(!limitOn && vol.allocated_gb != null
            ? { clear_allocation: true }
            : {}),
        },
      },
      { onSuccess: onClose },
    )
  }

  return (
    <FormDialog
      title={<>Edit drive “{driveName(vol)}”</>}
      size="lg"
      onClose={onClose}
      busy={updateVolume.isPending}
      action={{
        label: updateVolume.isPending ? 'Saving…' : 'Save',
        disabled: !canSave,
        onClick: save,
      }}
    >
      <div className="space-y-5">
        <p className="text-sm">
          <VolumeStatus state={vol.state} reason={vol.reason} fix={vol.fix} />
        </p>

        <div className="space-y-2">
          <FolderField
            path={path}
            onPath={setPath}
            onBrowse={() => setPicking(true)}
          />
          <InfoTip>
            This points the drive at a different folder. It does not move any
            files: Civex looks for them in the new folder.
          </InfoTip>
        </div>

        <SpaceLimit
          on={limitOn}
          onOn={setLimitOn}
          gb={limitGb}
          onGb={setLimitGb}
        />
        {updateVolume.isError && (
          <p
            role="alert"
            className="rounded-md border border-danger-muted bg-danger-subtle px-3 py-2 text-xs text-danger"
          >
            {errorMessage(updateVolume.error)}
          </p>
        )}
      </div>

      {picking && (
        <FolderPickerModal
          initialPath={cleanPath}
          onSelect={(chosen) => setPath(chosen)}
          onClose={() => setPicking(false)}
        />
      )}
    </FormDialog>
  )
}
