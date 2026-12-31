import { type Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { Card, Subheading } from '../ui'
import { counted, fieldLabel, labelOf, type Looked } from './labels'
import { shown, type Plan } from './plan'
import { notGiven, unmatched } from './tree'

/** The records the choices make, so far. */
export function Gets({
  look,
  plan,
  schemas,
}: {
  look: Looked | undefined
  plan: Plan
  schemas: Schema[]
}) {
  const found = look?.found
  const made = Object.entries(found?.counts ?? {})
  const value = (kind: string, field: string, name: string) => {
    const link = look?.links[`${kind}.${field}`]?.[name]
    if (link === undefined || link?.id) return link?.name ?? name
    return !link ? 'not chosen yet' : link.new ? `${name} (new)` : 'empty'
  }
  const top = found?.records ?? []
  const more = top.length ? (found?.counts[top[0].kind] ?? 0) - top.length : 0
  const names = look ? unmatched(look).length : 0
  return (
    <Card className="space-y-3">
      <Subheading as="h2">What you&apos;ll get</Subheading>
      {!found?.placed && !made.length && (
        <p className="text-sm text-fg-muted">
          Records appear here as you choose.
        </p>
      )}
      {top.map((r, i) => (
        <div key={i} className="border-b border-border pb-2 text-sm">
          <span className="break-words font-medium text-fg">
            {shown(r.name)}
          </span>{' '}
          <span className="text-fg-muted">{labelOf(r.kind, schemas)}</span>
          {Object.entries(r.values).map(([f, v]) => (
            <div key={f}>
              {fieldLabel(`${r.kind}.${f}`, schemas)}: {value(r.kind, f, v)}
            </div>
          ))}
          <div className="text-fg-muted">
            {[
              ...Object.entries(r.inside).map(([k, n]) =>
                counted(n, labelOf(k, schemas)),
              ),
              counted(r.files, 'file'),
            ].join(', ')}
          </div>
        </div>
      ))}
      {more > 0 && (
        <p className="text-sm text-fg-muted">
          And {more.toLocaleString()} more
        </p>
      )}
      {made.length > 0 && (
        <p className="text-sm text-fg">
          {made.map(([k, n]) => counted(n, labelOf(k, schemas))).join(', ')} in
          all
        </p>
      )}
      {made.map(([k]) => {
        const schema = schemas.find((s) => s.name === k)
        const missing = schema ? notGiven(plan, schema) : []
        return (
          missing.length > 0 && (
            <p key={k} className="text-sm text-fg-muted">
              Next asks for each {labelOf(k, schemas).toLowerCase()}&apos;s{' '}
              {missing.map((f) => displayLabel(f.name, f.label)).join(', ')}.
            </p>
          )
        )
      })}
      {names > 0 && (
        <p className="text-sm text-attention">
          {counted(names, 'name')} still to match with a record
        </p>
      )}
      {found &&
        (found.open ? (
          <p className="text-sm text-attention">
            {counted(found.open, 'file')} still to place: left out if you go on
            now
          </p>
        ) : (
          <p className="text-sm text-success">
            All files placed
            {found.skipped > 0 && `, ${found.skipped.toLocaleString()} skipped`}
          </p>
        ))}
    </Card>
  )
}
