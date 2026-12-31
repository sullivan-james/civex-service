import {
  type Choice,
  type FolderGroup,
  type Tally,
  type TreeRow,
} from '../../api/fileImports'
import { Button, Field, IconButton, Input } from '../ui'
import { ArrowUp, X } from '../ui/icons'
import { counted } from './labels'
import { type Option, partsOf } from './tree'
import { What } from './What'

/** Every file so called, however deep it is under each folder of the group. */
export function FileRuleRow({
  row,
  group,
  tally,
  says,
  options,
  onRow,
  onUp,
  onRemove,
  onMake,
  onShow,
}: {
  row: TreeRow
  group: FolderGroup
  tally: Tally | undefined
  says: React.ReactNode
  options: Option[]
  onRow: (row: TreeRow) => void
  /** Tried before the one above it; none: it is the first. */
  onUp?: () => void
  onRemove: () => void
  onMake: (value: string, then: (choice: Choice) => void) => void
  onShow: () => void
}) {
  const bad = (pattern: string | undefined) => partsOf(pattern ?? '') === null
  return (
    <div className="space-y-2 bg-canvas-subtle px-3 py-2">
      <div className="grid items-end gap-x-4 gap-y-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]">
        <Field label="Files called">
          <Input
            size="sm"
            className="w-full min-w-0 font-mono"
            placeholder="*.csv"
            value={row.match}
            invalid={bad(row.match)}
            onValue={(match) => onRow({ ...row, match })}
          />
        </Field>
        <Field
          label="In folders called"
          info="At any depth. * is anything; between slashes it is a regular expression. Empty: any folder."
        >
          <Input
            size="sm"
            className="w-full min-w-0 font-mono"
            placeholder="any"
            value={row.inside ?? ''}
            invalid={bad(row.inside)}
            onValue={(inside) => onRow({ ...row, inside })}
          />
        </Field>
        <div className="flex">
          {onUp && (
            <IconButton
              icon={ArrowUp}
              aria-label="Try this rule before the one above"
              onClick={onUp}
            />
          )}
          <IconButton
            icon={X}
            aria-label="Remove the rule"
            onClick={onRemove}
          />
        </div>
      </div>
      {!row.match && (
        <div className="flex flex-wrap gap-1">
          {group.types.filter(Boolean).map((t) => (
            <Button
              key={t}
              size="sm"
              variant="ghost"
              onClick={() => onRow({ ...row, match: `*${t}` })}
            >
              *{t}
            </Button>
          ))}
        </div>
      )}
      {row.match && (
        <div className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[minmax(0,1fr)_18rem]">
          <div className="text-sm">
            <Button size="sm" variant="link" onClick={onShow}>
              {counted(tally?.files ?? 0, 'file')}
            </Button>
            {says}
          </div>
          <What
            label={`What the files called ${row.match} are`}
            choice={row.parts[0] ?? undefined}
            options={options}
            kinds={!group.named.length}
            onChoice={(c) => onRow({ ...row, parts: c ? [c] : [] })}
            onMake={(value) =>
              onMake(value, (c) => onRow({ ...row, parts: [c] }))
            }
          />
        </div>
      )}
    </div>
  )
}
