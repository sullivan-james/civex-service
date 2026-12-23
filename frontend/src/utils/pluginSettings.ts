import type { ConfigProperty, StepInfo } from '../api/steps'
import { configType } from '../api/steps'
import type { DraftStep } from './workflowModel'

/**
 * What the builder needs to draw the form of one of civex's own steps, read
 * from what the step declares (`step.yaml`): each setting's title,
 * description, type, default, choices and `x-civex` hint. Nothing here knows
 * any particular step.
 */

export interface SettingHint {
  kind?:
    | 'field'
    | 'schema'
    | 'collection'
    | 'record'
    | 'pattern'
    | 'date_format'
    | 'filter'
    | 'field_values'
  /** The setting that names the kind of record (left blank: the workflow's). */
  of?: string
  dtypes?: string[]
  on?: string
  date_format?: string
  read_as?: string
  keys?: boolean
  /** A list of fields rather than one (`field` only). */
  many?: boolean
  pattern?: string
  advanced?: boolean
}

export interface Setting {
  key: string
  title: string
  description: string
  /** 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object' | 'any' */
  type: string
  required: boolean
  default: unknown
  /** The only values it takes. */
  choices?: string[]
  hint: SettingHint
}

type WithHint = ConfigProperty & {
  title?: string
  enum?: string[]
  'x-civex'?: SettingHint
}

/** "key_field" -> "Key field". */
export function titleOf(key: string): string {
  const words = key.replace(/_/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export function settingsOf(plugin: StepInfo | undefined): Setting[] {
  const schema = plugin?.config_schema
  const required = new Set(schema?.required ?? [])
  return Object.entries(schema?.properties ?? {}).map(([key, raw]) => {
    const prop = raw as WithHint
    const type = configType(prop).split(' | ')[0]
    return {
      key,
      title: prop.title ?? titleOf(key),
      description: prop.description ?? '',
      type,
      required: required.has(key),
      default: prop.default,
      choices: prop.enum,
      hint: prop['x-civex'] ?? {},
    }
  })
}

/** A step's settings that are blank but must be given. */
export function missingSettings(step: DraftStep, plugin: StepInfo | undefined) {
  return settingsOf(plugin).filter((s) => {
    if (!s.required) return false
    const v = step.config[s.key]
    return v === undefined || v === null || v === ''
  })
}
