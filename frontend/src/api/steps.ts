import { api } from './client'
import type { PortKind } from '../utils/workflowModel'

/** A port one of civex's own steps gets or gives. */
export interface Slot {
  name: string
  kind: PortKind
  required: boolean
  description: string
}

/** One of civex's own steps: its `step.yaml`. */
export interface StepInfo {
  /** What a step's `uses:` says (`civex/records`). */
  id: string
  name: string
  description: string
  gets: Slot[]
  gives: Slot[]
  config_schema: {
    properties?: Record<string, ConfigProperty>
    required?: string[]
  }
}

/** One config key in a step's JSON schema. An optional list or number is
 * `anyOf` its type and null, with no `type` of its own. */
export interface ConfigProperty {
  type?: string
  anyOf?: { type?: string }[]
  default?: unknown
  description?: string
}

/** The type to show for a config key: its own, or the non-null one it may be. */
export function configType(prop: ConfigProperty): string {
  if (prop.type) return prop.type
  const real = (prop.anyOf ?? [])
    .map((a) => a.type)
    .filter((t) => t && t !== 'null')
  return real.length > 0 ? real.join(' | ') : 'any'
}

export const stepsApi = {
  list: () => api.get<StepInfo[]>('/steps'),
}
