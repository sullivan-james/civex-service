import { countOf } from '../../lib/utils'
import { useState } from 'react'
import type { SavedImport, ScanSummary } from '../../api/fileImports'
import { formatSize } from '../../utils/storage'
import { FolderPickerModal } from '../settings/FolderPickerModal'
import { Button, CheckRow, FormError, ListButton, Subheading } from '../ui'

/** Step 1: which folder, what of it, and where its bytes go. The scan reads
 * names and sizes only, so the totals are there before anything is copied. */
export function FolderStep({
  folder,
  onFolder,
  scan,
  scanning,
  onStop,
  extensions,
  onExtensions,
  folders,
  onFolders,
  keep,
  onKeep,
  saved,
  onSaved,
  chosenSaved,
  error,
  onNext,
}: {
  folder: string
  onFolder: (folder: string) => void
  scan: ScanSummary | null
  scanning: boolean
  onStop: () => void
  extensions: string[]
  onExtensions: (next: string[]) => void
  folders: string[]
  onFolders: (next: string[]) => void
  keep: 'copy' | 'track'
  onKeep: (keep: 'copy' | 'track') => void
  saved: SavedImport[]
  onSaved: (s: SavedImport) => void
  chosenSaved: string | null
  error: string | null
  onNext: () => void
}) {
  const [picking, setPicking] = useState(false)
  const toggle = (list: string[], item: string, on: boolean) =>
    on ? [...list, item] : list.filter((x) => x !== item)

  return (
    <div className="space-y-6">
      {saved.length > 0 && (
        <section className="space-y-2">
          <Subheading>Start from a saved import</Subheading>
          <div className="space-y-1">
            {saved.map((s) => (
              <div key={s.key} className="flex items-center gap-2">
                <ListButton
                  className="min-w-0 flex-1"
                  onClick={() => onSaved(s)}
                  active={chosenSaved === s.key}
                >
                  <span className="font-medium">{s.spec.name}</span>
                  <span className="ml-2 text-fg-muted">
                    {[s.spec, ...(s.spec.also ?? [])]
                      .map((x) => x.kind)
                      .filter((k, i, all) => all.indexOf(k) === i)
                      .join(', ')}{' '}
                    in {s.spec.collection} · run {countOf(s.runs, 'time')}
                  </span>
                </ListButton>
                {s.last_run && (
                  <Button size="sm" to={`/import-files/runs/${s.last_run.id}`}>
                    Last run
                    {s.last_run.status === 'stopped' && ': stopped'}
                    {s.last_run.status === 'failed' && ': failed'}
                    {s.last_run.status === 'running' && ': running'}
                    {s.last_run.status === 'done' &&
                      !!s.last_run.counts.left &&
                      `: ${s.last_run.counts.left.toLocaleString()} to decide`}
                  </Button>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="space-y-2">
        <Subheading>Folder</Subheading>
        <div className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 font-mono text-sm break-all text-fg">
            {folder || 'No folder chosen'}
          </span>
          <Button
            variant={folder ? 'default' : 'primary'}
            onClick={() => setPicking(true)}
          >
            {folder ? 'Change…' : 'Choose…'}
          </Button>
          {scanning && <Button onClick={onStop}>Stop</Button>}
        </div>
        {scan && (
          <p className="text-sm text-fg-muted">
            {scan.files.toLocaleString()} files in{' '}
            {scan.folders.toLocaleString()} folders · {formatSize(scan.bytes)} (
            {scan.seconds.toFixed(1)} s)
            {scan.unreadable > 0 && ` · ${scan.unreadable} could not be read`}
            {scanning && ' · still looking…'}
          </p>
        )}
      </section>

      {scan && !scanning && (
        <>
          <section className="space-y-2">
            <Subheading>Types of file</Subheading>
            <div className="flex flex-wrap gap-2">
              {scan.extensions.slice(0, 12).map((g) => (
                <CheckRow
                  key={g.name}
                  compact
                  className="w-auto"
                  checked={
                    extensions.length === 0 || extensions.includes(g.name)
                  }
                  onChange={(on) => {
                    const all = scan.extensions.map((e) => e.name)
                    const now = extensions.length === 0 ? all : extensions
                    const next = toggle(now, g.name, on)
                    onExtensions(next.length === all.length ? [] : next)
                  }}
                  title={`${g.name || 'No extension'} · ${g.files.toLocaleString()} · ${formatSize(g.bytes)}`}
                />
              ))}
            </div>
          </section>
          {scan.top_folders.length > 1 && (
            <section className="space-y-2">
              <Subheading>Folders</Subheading>
              <div className="flex flex-wrap gap-2">
                {scan.top_folders.slice(0, 30).map((g) => (
                  <CheckRow
                    key={g.name}
                    compact
                    className="w-auto"
                    checked={folders.length === 0 || folders.includes(g.name)}
                    onChange={(on) => {
                      const all = scan.top_folders.map((t) => t.name)
                      const now = folders.length === 0 ? all : folders
                      const next = toggle(now, g.name, on)
                      onFolders(next.length === all.length ? [] : next)
                    }}
                    title={`${g.name} · ${g.files.toLocaleString()} · ${formatSize(g.bytes)}`}
                  />
                ))}
              </div>
            </section>
          )}
          <section className="space-y-2">
            <Subheading>Where the files are kept</Subheading>
            <div className="grid gap-2 sm:grid-cols-2">
              <CheckRow
                checked={keep === 'copy'}
                onChange={() => onKeep('copy')}
                title="Copy into Civex storage"
                description="The drive can be put away afterwards."
              />
              <CheckRow
                checked={keep === 'track'}
                onChange={(on) => onKeep(on ? 'track' : 'copy')}
                title="Track them where they are"
                description="Civex reads them on their drive and never changes them. The drive must be connected to use them."
              />
            </div>
          </section>
        </>
      )}

      <FormError message={error} />
      <div className="flex gap-2">
        <Button
          variant="primary"
          disabled={!scan || scanning || scan.files === 0}
          onClick={onNext}
        >
          Next: what it holds
        </Button>
      </div>

      {picking && (
        <FolderPickerModal
          initialPath={folder || undefined}
          onSelect={onFolder}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  )
}
