import { useState } from 'react'
import { type FileImportSpec } from '../../api/fileImports'
import { type Schema } from '../../api/schemas'
import { useFolderView } from '../../hooks/useFileImports'
import { errorMessage } from '../../lib/errors'
import { ListButton, Options, Select, Spinner, Subheading } from '../ui'
import { ChevronDown, ChevronRight } from '../ui/icons'
import { fieldLabel, labelOf } from './labels'

const TONE: Record<string, string> = {
  open: 'text-attention',
  skip: 'text-fg-subtle',
}

/** The folder itself, beside the choices: where every file goes, as it is
 * said. `show` is what is asked for: a place, or one row of the choices. */
export function FolderExplorer({
  scan,
  plan,
  schemas,
  show,
  onShow,
}: {
  scan: string
  plan: FileImportSpec
  schemas: Schema[]
  show: string
  onShow: (show: string) => void
}) {
  const [opened, setOpened] = useState<string[]>([])
  const [closed, setClosed] = useState<string[]>([])
  const asked = useFolderView(scan, { spec: plan, opened, show })
  const view = asked.data
  const place = (id: string) =>
    id === 'open'
      ? 'To place'
      : id === 'skip'
        ? 'Skipped'
        : `${labelOf(id.split('.')[0], schemas)}: ${fieldLabel(id, schemas)}`
  const goes = Object.entries(view?.goes ?? {})
  const order = (id: string) => (id === 'open' ? 0 : id === 'skip' ? 2 : 1)
  // Asked for by what it goes to, folders come open: closing one hides its own.
  const lines = (view?.lines ?? []).filter(
    (l) => !closed.some((c) => l.path.startsWith(`${c}/`)),
  )
  const toggle = (path: string, open: boolean) => {
    const without = (of: string[]) => of.filter((p) => p !== path)
    setOpened(open ? without(opened) : [...without(opened), path])
    setClosed(open ? [...without(closed), path] : without(closed))
  }
  return (
    <section className="space-y-2">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
        <Subheading as="h2">Where the files go</Subheading>
        <Select
          size="sm"
          aria-label="Show"
          value={show}
          onValue={(v) => {
            setClosed([])
            onShow(v)
          }}
        >
          <option value="">All files</option>
          {show.startsWith('row:') && (
            <option value={show}>Those of one rule</option>
          )}
          <Options
            of={goes.sort((a, b) => order(a[0]) - order(b[0]))}
            by={([id, n]) => [id, `${place(id)} (${n.toLocaleString()})`]}
          />
        </Select>
      </div>
      <div
        className="max-h-[60vh] overflow-auto rounded-md border border-border py-1 text-sm"
        aria-busy={asked.isFetching}
      >
        {!view &&
          (asked.error ? (
            // Not asked again until a choice changes: a spinner would turn
            // for ever.
            <p role="alert" className="px-3 py-2 text-danger">
              {errorMessage(asked.error)}
            </p>
          ) : (
            <div className="p-3">
              <Spinner />
            </div>
          ))}
        {view && !lines.length && (
          <p className="px-3 py-2 text-fg-muted">No files.</p>
        )}
        {lines.map((l) => {
          const name = l.path.split('/').pop()
          const ids = Object.keys(l.goes)
          const said = ids.map(place).join(', ')
          const open = l.open && !closed.includes(l.path)
          const pad = { paddingLeft: `${l.path.split('/').length * 0.9}rem` }
          const right = (
            <span
              className={`ml-auto max-w-[45%] shrink-0 truncate pl-2 text-xs ${
                ids.length === 1 ? (TONE[ids[0]] ?? 'text-accent') : ''
              }`}
              title={said}
            >
              {ids.length > 1 && l.goes.open ? (
                <span className="text-attention">
                  {l.goes.open.toLocaleString()} to place
                </span>
              ) : (
                said
              )}
            </span>
          )
          return l.folder ? (
            <ListButton
              key={l.path}
              aria-expanded={open}
              className="flex! min-h-8! items-center gap-1 py-1!"
              style={pad}
              onClick={() => toggle(l.path, open)}
            >
              {open ? (
                <ChevronDown size={14} className="shrink-0 text-fg-subtle" />
              ) : (
                <ChevronRight size={14} className="shrink-0 text-fg-subtle" />
              )}
              <span className="truncate text-fg" title={name}>
                {name}
              </span>
              <span className="shrink-0 text-xs text-fg-muted">
                {l.files.toLocaleString()}
                {l.is_ && ` · ${place(l.is_)}`}
              </span>
              {right}
            </ListButton>
          ) : (
            <div
              key={l.path}
              className="flex min-h-7 items-center pr-3"
              style={pad}
            >
              <span className="truncate pl-4 text-fg-muted" title={name}>
                {name}
              </span>
              {right}
            </div>
          )
        })}
      </div>
    </section>
  )
}
