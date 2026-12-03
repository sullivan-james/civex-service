import type { TrialResult } from '../api/workflows'
import { CHANGE_OPS, type ChangeOp } from './workflowModel'

/** What a test changed that Permissions doesn't allow, per step and kind (or
 * collection): one line each, with the rule that would allow it. */
export interface PermissionGap {
  step: string | null
  kind?: string
  collection?: string
  fields: string[]
  ops: ChangeOp[]
}

/** A row of a trial's save stage, where civex reports one. */
interface SaveRow {
  kind?: string | null
  collection?: string | null
  field?: string | null
  op?: string | null
  step?: string | null
  not_allowed?: number | boolean | null
}

const opOf = (op: string | null | undefined): ChangeOp => {
  if (op === 'create' || op === 'add') return 'add'
  if (CHANGE_OPS.includes(op as ChangeOp)) return op as ChangeOp
  return 'update'
}

/** The gaps a trial result shows: from `not_allowed`, else from the rows of
 * its save stage that were refused. */
export function permissionGaps(
  result:
    | (TrialResult & { save?: { rows?: SaveRow[] } | SaveRow[] | null })
    | null
    | undefined,
): PermissionGap[] {
  if (!result) return []
  const rows: SaveRow[] = result.not_allowed?.length
    ? result.not_allowed
    : (Array.isArray(result.save)
        ? result.save
        : (result.save?.rows ?? [])
      ).filter((r) => !!r.not_allowed)
  const out: PermissionGap[] = []
  for (const r of rows) {
    const kind = r.collection ? undefined : (r.kind ?? undefined)
    const collection = r.collection ?? undefined
    if (!kind && !collection) continue
    const step = r.step ?? null
    let gap = out.find(
      (g) => g.step === step && g.kind === kind && g.collection === collection,
    )
    if (!gap) {
      gap = { step, kind, collection, fields: [], ops: [] }
      out.push(gap)
    }
    const op = opOf(r.op)
    if (!gap.ops.includes(op)) gap.ops.push(op)
    if (r.field && !gap.fields.includes(r.field)) gap.fields.push(r.field)
  }
  return out
}
