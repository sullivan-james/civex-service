import type { ReactNode } from 'react'
import type { AuditLogEntry } from '../api/audit'
import { summarise as summariseRestrictions } from './restrictions'

export interface AuditSummary {
  title: string
  detail: ReactNode
}

const quoted = (v: unknown) =>
  typeof v === 'string' && v ? `"${v}"` : '(none)'

const KINDS: Record<string, string> = {
  schema: 'Schema',
  field: 'Field',
  dataset: 'Collection',
}

/** What an edit changed, in words. What a kind of thing doesn't have is the
 * same (absent) before and after. */
function edits(
  kind: string,
  was: Record<string, unknown>,
  is: Record<string, unknown>,
): string[] {
  const changed = (key: string) =>
    JSON.stringify(was[key]) !== JSON.stringify(is[key])
  const rules = (data: Record<string, unknown>) =>
    summariseRestrictions(
      (data.restrictions as Record<string, unknown>) ?? {},
      String(is.dtype ?? was.dtype ?? ''),
    ) || '(none)'
  const out: string[] = []
  if (changed('name')) out.push(`renamed "${was.name}" → "${is.name}"`)
  if (changed('label'))
    out.push(`label ${quoted(was.label)} → ${quoted(is.label)}`)
  if (changed('description'))
    out.push(
      kind === 'Collection'
        ? `description ${quoted(was.description)} → ${quoted(is.description)}`
        : 'description changed',
    )
  // Entries from before templates carried a `display_fields` list.
  if (changed('display_template') || changed('display_fields'))
    out.push('record name changed')
  if (changed('required'))
    out.push(is.required ? 'made required' : 'made optional')
  if (changed('restrictions'))
    out.push(`restrictions ${rules(was)} → ${rules(is)}`)
  if (changed('default_value')) out.push('default value changed')
  return out
}

/** Title and before/after detail for an entry about a schema, a field or a
 * collection. */
export function describeAuditEntry(entry: AuditLogEntry): AuditSummary {
  const was = entry.old_data ?? {}
  const is = entry.new_data ?? {}
  const kind = KINDS[entry.entity_type]
  const what = `${kind} "${is.name ?? was.name}"`
  const isField = kind === 'Field'
  switch (entry.action) {
    case 'create':
      if (isField)
        return {
          title: `${what} added`,
          detail: is.dtype ? `Type: ${is.dtype}` : null,
        }
      return { title: `${what} created`, detail: null }
    case 'delete':
      if (isField) return { title: `${what} removed`, detail: null }
      return {
        title: `${what} deleted`,
        detail: `Moved to Recently Deleted, along with every record ${kind === 'Schema' ? 'of' : 'in'} it.`,
      }
    case 'restore':
      return {
        title: `${what} restored`,
        detail: isField
          ? null
          : 'Records cascade-deleted with it were restored too.',
      }
    case 'purge':
      return { title: `${what} permanently deleted`, detail: null }
    default:
      return {
        title: `${what} updated`,
        detail: edits(kind, was, is).join('; ') || null,
      }
  }
}
