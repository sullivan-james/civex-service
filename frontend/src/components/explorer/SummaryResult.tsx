import type { RecordSummary, SummaryRow } from '../../api/records'
import { useFieldTypes } from '../../hooks/useFieldTypes'
import { DataTable, type DataTableColumn } from '../ui'
import type { FilterTreeWire } from '../../utils/filterTree'
import { compareSummaryCells, formatSummaryValue } from '../../utils/summary'

const TOTAL_ID = '__total'

type Row = { id: string; row: SummaryRow | null; cells: unknown[] }

/** A summary as a table: groups, their measures, a total. A row lists its
 * records when `onDrill` is given. */
export function SummaryResult({
  data,
  isLoading = false,
  isFetching = false,
  sort,
  onDrill,
}: {
  data: RecordSummary | undefined
  isLoading?: boolean
  isFetching?: boolean
  sort: { column: string; direction: 'asc' | 'desc' } | null
  onDrill?: (where: FilterTreeWire) => void
}) {
  const types = useFieldTypes()
  const measureHelp = new Map(
    (types?.summary_measures ?? []).map((m) => [m.key, m.help]),
  )
  const groupCols = data?.group_columns ?? []
  const measureCols = data?.measure_columns ?? []
  const rows: Row[] = (data?.rows ?? []).map((row, i) => ({
    id: String(i),
    row,
    cells: [...row.groups.map((g) => g.value), ...row.values],
  }))
  const sortIndex = sort
    ? [...groupCols, ...measureCols].findIndex((c) => c.key === sort.column)
    : -1
  if (sort && sortIndex >= 0) {
    const dir = sort.direction === 'desc' ? -1 : 1
    rows.sort(
      (a, b) =>
        dir * compareSummaryCells(a.cells[sortIndex], b.cells[sortIndex]),
    )
  }
  if (data)
    rows.push({
      id: TOTAL_ID,
      row: null,
      cells: [...groupCols.map(() => null), ...data.total],
    })

  const columns: DataTableColumn<Row>[] = [
    ...groupCols.map<DataTableColumn<Row>>((c, i) => ({
      key: c.key,
      header: c.label,
      render: (r) =>
        r.row === null ? (
          i === 0 ? (
            <span className="font-semibold">Total</span>
          ) : null
        ) : (
          <span
            className={
              r.row.groups[i].value === null || r.row.groups[i].precision
                ? 'italic text-fg-muted'
                : undefined
            }
          >
            {r.row.groups[i].label}
          </span>
        ),
    })),
    ...measureCols.map<DataTableColumn<Row>>((c, i) => ({
      key: c.key,
      header: c.unit ? `${c.label} (${c.unit})` : c.label,
      headerTitle: measureHelp.get(c.measure),
      align: 'right',
      render: (r) => (
        <span className={r.row === null ? 'font-semibold' : undefined}>
          {formatSummaryValue(r.cells[groupCols.length + i])}
        </span>
      ),
    })),
  ]

  return (
    <div className="space-y-2">
      {data?.truncated && (
        <p className="text-sm text-fg-muted">
          Only the first {data.limit.toLocaleString()} groups are shown.
        </p>
      )}
      {data?.timezone && (
        <p className="text-xs text-fg-muted">
          Dates and times are grouped in {data.timezone}.
        </p>
      )}
      <div className={isFetching && data ? 'opacity-70' : undefined}>
        <DataTable
          columns={columns}
          rows={rows}
          getRowId={(r) => r.id}
          isLoading={isLoading}
          emptyTitle="Nothing to summarise"
          sort={
            sort ? { key: sort.column, direction: sort.direction } : undefined
          }
          onRowClick={
            onDrill
              ? (r) => {
                  if (r.row?.where) onDrill(r.row.where)
                }
              : undefined
          }
          rowClassName={(r) =>
            r.row === null
              ? 'border-t-2 border-border'
              : r.row.where && onDrill
                ? 'cursor-pointer'
                : ''
          }
          dense
        />
      </div>
    </div>
  )
}
