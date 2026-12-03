import { saveLine, type SaveRow, type SaveStage } from '../../api/saveStage'

const plural = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

const OPS: Record<string, string> = {
  add: 'New records',
  delete: 'Deleted records',
}

const what = (r: SaveRow) => {
  const kind = r.kind ?? r.collection ?? 'Records'
  return r.field ? `${kind} · ${r.field}` : `${kind} · ${OPS[r.op] ?? r.op}`
}

/** The save stage's rows: each kind and field, with what became of its
 * changes. */
/** Only fields that were saved or refused get a row: the unchanged ones are
 * counted in the line above. */
export function SaveRows({
  stage,
  trial = false,
}: {
  stage: SaveStage
  trial?: boolean
}) {
  const rows = stage.rows.filter((r) => r.saved > 0 || r.not_allowed > 0)
  return (
    <section
      aria-label={trial ? 'Would save' : 'Save changes'}
      className="flex flex-col gap-2 rounded-md border border-border px-4 py-2 text-sm"
    >
      <p>{saveLine(stage, trial)}</p>
      {rows.length > 0 && (
        <table className="w-full text-xs">
          <thead className="text-left text-fg-muted">
            <tr>
              <th className="py-1 font-medium">Field</th>
              <th className="py-1 font-medium">
                {trial ? 'Would save' : 'Saved'}
              </th>
              <th className="py-1 font-medium">Not allowed</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={`${r.kind}/${r.collection}/${r.op}/${r.field}`}
                className="border-t border-border-muted"
              >
                <td className="py-1">{what(r)}</td>
                <td className="py-1">{r.saved || ''}</td>
                <td className="py-1">
                  {r.not_allowed ? (
                    <>
                      {r.not_allowed}
                      {r.reason && (
                        <span className="text-fg-muted"> ({r.reason})</span>
                      )}
                    </>
                  ) : (
                    ''
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {stage.more_rows > 0 && (
        <p className="text-xs text-fg-muted">
          and {plural(stage.more_rows, 'more field')}
        </p>
      )}
    </section>
  )
}
