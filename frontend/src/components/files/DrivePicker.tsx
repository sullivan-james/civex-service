import { formatSize } from '../../utils/storage'
import { Select, Options } from '../ui'
import { PROJECT } from '../../hooks/useDriveChoice'

export function DrivePicker({
  label,
  value,
  targets,
  allowProject,
  need,
  free,
  tooBig,
  onChange,
}: {
  label: string
  value: string
  targets: { name: string; label?: string; disk_free_bytes: number | null }[]
  allowProject: boolean
  need: number
  free: number | null
  tooBig: boolean
  onChange: (volume: string) => void
}) {
  return (
    <>
      <label className="block">
        <span className="mb-1 block font-medium text-fg">{label}</span>
        <Select value={value} onValue={onChange}>
          {allowProject && <option value={PROJECT}>The project folder</option>}
          <Options
            of={targets}
            by={(v) => [
              v.name,
              `${v.label || v.name}${
                v.disk_free_bytes != null
                  ? ` — ${formatSize(v.disk_free_bytes)} free`
                  : ''
              }`,
            ]}
          />
        </Select>
      </label>
      {tooBig && (
        <p role="alert" className="text-danger">
          Not enough room: this needs {formatSize(need)} and “{value}” has{' '}
          {formatSize(free)} free.
        </p>
      )}
    </>
  )
}
