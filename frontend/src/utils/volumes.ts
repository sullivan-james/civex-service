import type { VolumeStats } from '../api/store'
import type { Tone } from '../components/ui'

export type VolumeState = VolumeStats['state']

export const STATE_LABEL: Record<VolumeState, string> = {
  online: 'Online',
  offline: 'Offline',
  wrong_drive: 'Wrong drive',
  readonly: 'Read-only',
  retired: 'Retired',
}

/** The colour of a volume's state, everywhere it is shown. */
export const STATE_TONE: Record<VolumeState, Tone> = {
  online: 'ok',
  offline: 'attention',
  readonly: 'attention',
  wrong_drive: 'danger',
  retired: 'neutral',
}

/** States where the volume's files can't be reached or it needs a decision. */
export const NEEDS_ATTENTION: ReadonlyArray<VolumeState> = [
  'offline',
  'wrong_drive',
]

/** What a volume is called: its label, else its key (also for a volume this
 * computer doesn't know, e.g. one named in another device's message). Every
 * place that shows a volume uses this; URLs and requests keep the key. */
export function volumeLabel(
  key: string,
  volumes: ReadonlyArray<Pick<VolumeStats, 'name' | 'label'>> | undefined,
): string {
  if (!Array.isArray(volumes)) return key
  return volumes.find((v) => v.name === key)?.label || key
}

/** What a volume from the volumes list is called. */
export function driveName(v: Pick<VolumeStats, 'name' | 'label'>): string {
  return v.label || v.name
}
