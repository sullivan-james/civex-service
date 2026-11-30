import { api } from './client'

export interface IOSpec {
  name: string
  type: string
  required: boolean
  description: string
  /** A result to show after a Try, not one a later step is offered. */
  detail?: boolean
}

export interface StepInfo {
  id: string
  name: string
  description: string
  category: string
  capabilities: string[]
  // null = step declared no contract in this direction; [] = it declared
  // it has none (see BuiltinStep.inputs)
  inputs: IOSpec[] | null
  outputs: IOSpec[] | null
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
