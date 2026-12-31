/** How many rows are read out before "and N more". */
const NUMBERS_UP_TO = 60

/** A chart's numbers as text for a screen reader, which the drawing says
 * nothing to: one line per bar or per date (`format.ts` writes them). Not
 * shown on screen. */
export function ChartNumbers({
  label,
  rows,
}: {
  /** What the numbers are: the chart's title. */
  label: string
  rows: string[]
}) {
  if (rows.length === 0) return null
  const more = rows.length - NUMBERS_UP_TO
  return (
    <ul className="sr-only" aria-label={`${label}, as numbers`}>
      {rows.slice(0, NUMBERS_UP_TO).map((row, i) => (
        <li key={i}>{row}</li>
      ))}
      {more > 0 && <li>and {more.toLocaleString()} more</li>}
    </ul>
  )
}
