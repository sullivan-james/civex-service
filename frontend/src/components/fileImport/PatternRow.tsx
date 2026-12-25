import { counted } from './labels'
import { type Choice, type Tally, type TreeRow } from '../../api/fileImports'
import { IconButton, InfoTip, Input } from '../ui'
import { ArrowUp, X } from '../ui/icons'
import { What } from './What'
import { partsOf, type Option } from './tree'

/** Folders matched by how their names are written, and what each part is. */
export function PatternRow({
  row,
  reads,
  tally,
  says,
  below,
  options,
  onRow,
  onUp,
  onRemove,
  onMake,
}: {
  row: TreeRow
  /** What each part reads: a few examples. */
  reads: string[][]
  tally: Tally | undefined
  says: React.ReactNode
  /** What is still asked of the names it reads. */
  below?: React.ReactNode
  options: Option[]
  onRow: (row: TreeRow) => void
  /** Tried before the one above it; none: it is the first. */
  onUp?: () => void
  onRemove: () => void
  onMake: (value: string, then: (choice: Choice) => void) => void
}) {
  const parts = partsOf(row.match)
  const n = parts ?? 1
  const put = (i: number, c: Choice | null) =>
    onRow({
      ...row,
      parts: Array.from({ length: n }, (_, at) =>
        at === i ? c : (row.parts[at] ?? null),
      ),
    })
  // A part of a name is a value: only a whole name can be files or a folder.
  const some =
    n > 1 ? options.filter((o) => o.choice.goes === 'field') : options
  return (
    <div className="space-y-2 bg-canvas-subtle px-3 py-2">
      <div className="flex items-center gap-2">
        <Input
          size="sm"
          className="w-full min-w-0 font-mono"
          aria-label="Pattern"
          placeholder="Folders called: wav*   or   {1}_{2}   or   /s(\d+)/"
          value={row.match}
          invalid={parts === null}
          onValue={(match) =>
            onRow({
              ...row,
              match,
              parts: row.parts.slice(0, partsOf(match) ?? row.parts.length),
            })
          }
        />
        <InfoTip>
          * is anything. {'{1}'} and {'{2}'} are parts of the name, each with
          its own meaning. Between slashes it is a regular expression, and its
          groups are the parts. A folder set by its own name keeps that; after
          that the first pattern that matches is used.
        </InfoTip>
        {onUp && (
          <IconButton
            icon={ArrowUp}
            aria-label="Try this rule before the one above"
            onClick={onUp}
          />
        )}
        <IconButton
          icon={X}
          aria-label="Remove the pattern"
          onClick={onRemove}
        />
      </div>
      {row.match && (
        <div className="text-sm text-fg-muted">
          {parts === null
            ? 'That is not a regular expression yet.'
            : `${counted(tally?.folders ?? 0, 'folder')} match`}
          {!!tally?.unread && (
            <span className="text-attention">
              {` · ${counted(tally.unread, 'folder')} so called can't be read as what you chose: `}
              numbers and dates must be in the name
            </span>
          )}
        </div>
      )}
      {says && <div className="text-sm">{says}</div>}
      {Array.from({ length: n }, (_, i) => (
        <div
          key={i}
          className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1fr)_18rem]"
        >
          <span className="truncate text-sm text-fg-muted">
            {n > 1 && `Part ${i + 1}: `}
            {(reads[i] ?? []).join(', ')}
          </span>
          <What
            label={n > 1 ? `What part ${i + 1} is` : 'What these folders are'}
            choice={row.parts[i] ?? undefined}
            none={n > 1 ? 'Ignore' : undefined}
            options={some}
            kinds={false}
            onChoice={(c) => put(i, c)}
            onMake={(value) => onMake(value, (c) => put(i, c))}
          />
        </div>
      ))}
      {below}
    </div>
  )
}
