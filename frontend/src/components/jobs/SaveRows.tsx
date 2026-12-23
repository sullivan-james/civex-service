import { saveLine, type SaveRow, type SaveStage } from '../../api/saveStage'

const plural = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? '' : 's'}`

const what = (r: SaveRow) => {
  const kind = r.kind ?? r.collection ?? 'Records'
  return r.field ? `${kind} · ${r.field}` : `${kind} · New records`
}

/** What was saved per kind and field; what was already so is only counted,
 * in the line above. */
export function SaveRows({
  stage,
  trial = false,
}: {
  stage: SaveStage
  trial?: boolean
}) {
  const rows = stage.rows.filter((r) => r.saved > 0)
  return (
    <section
      aria-label={trial ? 'Would save' : 'Save changes'}
      className="flex flex-col gap-2 rounded-md border border-border px-4 py-2 text-sm"
    >
      <p>{saveLine(stage, trial)}</p>
      {rows.length > 0 && (
        // eslint-disable-next-line no-restricted-syntax -- a few rows of counts
        <table className="w-full text-xs">
          <thead className="text-left text-fg-muted">
            <tr>
              <th className="py-1 font-medium">Field</th>
              <th className="py-1 font-medium">
                {trial ? 'Would save' : 'Saved'}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={`${r.kind}/${r.collection}/${r.op}/${r.field}`}
                className="border-t border-border-muted"
              >
                <td className="py-1">{what(r)}</td>
                <td className="py-1">{r.saved.toLocaleString()}</td>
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
