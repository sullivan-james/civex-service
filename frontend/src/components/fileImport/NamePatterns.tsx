import { useState } from 'react'
import { type FieldRule, type Look } from '../../api/fileImports'
import { type Schema } from '../../api/schemas'
import { displayLabel } from '../../utils/naming'
import { Button, IconButton, InfoTip, Input, Options, Select } from '../ui'
import { X } from '../ui/icons'
import { shown } from './plan'
import { partsOf } from './tree'

const READ = ['string', 'longtext', 'integer', 'float', 'date', 'datetime']

/** What a rule reads from a sample of names, and how many it can't. */
export function Reads({
  of,
}: {
  of: Look['read'][string][string] | undefined
}) {
  if (!of) return null
  return (
    <span>
      {of.examples.map(shown).join(', ')}
      {of.reads > of.examples.length && '…'}
      {of.reads < of.of && (
        <span className="text-attention">
          {' '}
          {(of.of - of.reads).toLocaleString()} of {of.of.toLocaleString()}{' '}
          names don&apos;t have it
        </span>
      )}
    </span>
  )
}

/** The person's own patterns for the names of files, each part a field. */
export function NamePatterns({
  schema,
  rules,
  read,
  onRules,
}: {
  schema: Schema
  rules: FieldRule[]
  read: Look['read'][string] | undefined
  onRules: (next: FieldRule[]) => void
}) {
  const said = [...new Set(rules.flatMap((r) => (r.shape ? [r.shape] : [])))]
  const [draft, setDraft] = useState<string | null>(null)
  const shapes = draft === null ? said : [...said, draft]
  const fields = schema.fields.filter((f) => READ.includes(f.type))
  /** The pattern written otherwise. A part it no longer has reads nothing: its
   * row is gone, so its field must be too. */
  const rewrite = (shape: string, next: string) => {
    const parts = partsOf(next)
    const left = rules.flatMap((r) =>
      r.shape !== shape
        ? [r]
        : parts !== null && (r.part ?? 0) >= parts
          ? []
          : [{ ...r, shape: next }],
    )
    onRules(left)
    if (!left.some((r) => r.shape === next)) setDraft(next)
  }
  return (
    <>
      {shapes.map((shape, at) => {
        const parts = partsOf(shape)
        const isDraft = at === said.length
        return (
          <div key={at} className="space-y-2 bg-canvas-subtle px-3 py-2">
            <div className="flex items-center gap-2">
              <Input
                size="sm"
                className="w-full min-w-0 font-mono"
                aria-label="Pattern for file names"
                placeholder="sel_{1}_*   or   /sel_(\d+)_.*/"
                value={shape}
                invalid={parts === null}
                onValue={(next) =>
                  isDraft
                    ? setDraft(next)
                    : next
                      ? rewrite(shape, next)
                      : (onRules(rules.filter((r) => r.shape !== shape)),
                        setDraft(''))
                }
              />
              <InfoTip>
                The whole name; its ending, such as .csv, may be left out. * is
                anything. {'{1}'} and {'{2}'} are parts to read. Between slashes
                it is a regular expression, and its groups are the parts.
              </InfoTip>
              <IconButton
                icon={X}
                aria-label="Remove the pattern for file names"
                onClick={() =>
                  isDraft
                    ? setDraft(null)
                    : onRules(rules.filter((r) => r.shape !== shape))
                }
              />
            </div>
            {shape &&
              Array.from({ length: parts ?? 0 }, (_, part) => {
                const rule = rules.find(
                  (r) => r.shape === shape && (r.part ?? 0) === part,
                )
                return (
                  <div
                    key={part}
                    className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1fr)_18rem]"
                  >
                    <span className="text-sm text-fg-muted">
                      Part {part + 1}{' '}
                      {rule && <Reads of={read?.[rule.field]} />}
                    </span>
                    <Select
                      size="sm"
                      className="w-full min-w-0"
                      aria-label={`What part ${part + 1} of the name is`}
                      value={rule?.field ?? ''}
                      onValue={(v) => {
                        const f = fields.find((x) => x.name === v)
                        onRules([
                          ...rules.filter((r) => r !== rule && r.field !== v),
                          ...(f
                            ? [
                                {
                                  field: f.name,
                                  dtype:
                                    f.type === 'longtext' ? 'string' : f.type,
                                  patterns: [],
                                  shape,
                                  part,
                                  where: `${shape} ${part + 1}`,
                                },
                              ]
                            : []),
                        ])
                        // Kept while no part of it is said.
                        const others = rules.some(
                          (r) => r.shape === shape && r !== rule,
                        )
                        setDraft(f || others ? null : shape)
                      }}
                    >
                      <option value="">Ignore</option>
                      <Options
                        of={fields}
                        by={(f) => [f.name, displayLabel(f.name, f.label)]}
                      />
                    </Select>
                  </div>
                )
              })}
          </div>
        )
      })}
      {draft === null && (
        <div className="px-3 py-1">
          <Button size="sm" variant="ghost" onClick={() => setDraft('')}>
            Write my own pattern
          </Button>
        </div>
      )}
    </>
  )
}
