import type { ReactNode } from 'react'
import { useIsDesktop } from '../../hooks/useIsDesktop'
import { browseFolderDesktop } from '../../utils/nativeFolder'
import { Button, Checkbox, Field, Input } from '../ui'

/** A drive's folder: typed, or picked here or in the system's own dialog. */
export function FolderField({
  path,
  onPath,
  onBrowse,
  required,
  placeholder,
}: {
  path: string
  onPath: (path: string) => void
  onBrowse: () => void
  required?: boolean
  placeholder?: string
}) {
  const isDesktop = useIsDesktop()
  return (
    <div className="flex items-end gap-2">
      <Field label="Folder" className="flex-1" required={required}>
        <Input
          value={path}
          onChange={(e) => onPath(e.target.value)}
          placeholder={placeholder}
          className="font-mono"
        />
      </Field>
      <Button onClick={onBrowse}>Browse…</Button>
      {isDesktop && (
        <Button
          onClick={async () => {
            const chosen = await browseFolderDesktop()
            if (chosen) onPath(chosen)
          }}
        >
          System dialog…
        </Button>
      )}
    </div>
  )
}

/** How much of a drive Civex may use, or no limit. */
export function SpaceLimit({
  on,
  onOn,
  gb,
  onGb,
  children,
}: {
  on: boolean
  onOn: (on: boolean) => void
  gb: string
  onGb: (gb: string) => void
  /** Said beside the amount. */
  children?: ReactNode
}) {
  return (
    <div className="space-y-1">
      <label className="flex cursor-pointer items-center gap-2 text-sm text-fg">
        <Checkbox checked={on} onChange={(e) => onOn(e.target.checked)} />
        Limit how much space Civex may use
      </label>
      {on && (
        <div className="ml-6 flex items-center gap-2">
          <Input
            type="number"
            min="0.1"
            step="0.1"
            aria-label="Space limit in GB"
            value={gb}
            onChange={(e) => onGb(e.target.value)}
            className="w-32"
          />
          <span className="text-sm text-fg-muted">GB</span>
          {children}
        </div>
      )}
    </div>
  )
}
