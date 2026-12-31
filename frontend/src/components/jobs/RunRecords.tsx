import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { runsApi, type RunRecordRow } from '../../api/workflows'
import {
  Badge,
  Button,
  DataTable,
  Pagination,
  Problem,
  Select,
  Spinner,
  type DataTableColumn,
  Options,
} from '../ui'
import { stepStatusLabel } from '../../utils/glossary'
import { formatElapsed, STATUS_VARIANT } from '../../pages/hostedRuns'
import { livePoll } from '../../hooks/useLiveUpdates'

/** Rows a page. */
export const RECORDS_PAGE = 50
/** Fields shown as old → new before they become a count. */
const SHOWN_FIELDS = 3
/** The filter for records the run changed or that failed. */
const CHANGED = 'changed'

const show = (v: unknown): string => {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'object') {
    const f = v as { filename?: string }
    return f.filename ?? JSON.stringify(v).slice(0, 60)
  }
  const s = String(v)
  return s.length > 60 ? `${s.slice(0, 60)}…` : s
}

// A change that names no field says nothing ("X changed:"): left out.
const changesOf = (row: RunRecordRow) =>
  row.changes.filter(
    (c) => c.action !== 'changed' || c.field_count > 0 || c.fields.length > 0,
  )

const changedAny = (row: RunRecordRow) =>
  changesOf(row).length > 0 || row.more_changes > 0

/** What a record's run changed: old → new for a few fields, else a count
 * that opens to the fields' names. Nothing for a record it left as it was. */
function Changes({ row }: { row: RunRecordRow }) {
  const [open, setOpen] = useState(false)
  const changes = changesOf(row)
  if (!changedAny(row)) return null
  return (
    <ul className="flex flex-col gap-0.5">
      {changes.map((c) => {
        const own = c.record_id === row.record_id
        const prefix = own ? '' : `${c.name ?? 'A record'} ${c.action}: `
        if (c.action !== 'changed' || c.field_count <= SHOWN_FIELDS)
          return (
            <li key={c.record_id}>
              {prefix}
              {c.action === 'changed'
                ? c.fields.map((f, i) => (
                    <span key={f.field}>
                      {i > 0 && ' · '}
                      <span className="text-fg-muted">{f.label}</span>{' '}
                      <span className="line-through decoration-fg-subtle">
                        {show(f.before)}
                      </span>{' '}
                      → {show(f.after)}
                    </span>
                  ))
                : !prefix && c.action}
            </li>
          )
        return (
          <li key={c.record_id}>
            {prefix}
            <Button
              variant="link"
              size="sm"
              aria-expanded={open}
              onClick={() => setOpen((o) => !o)}
            >
              {c.field_count.toLocaleString()} fields
            </Button>
            {open && (
              <span className="text-fg-muted">
                : {c.field_names.join(', ')}
              </span>
            )}
          </li>
        )
      })}
      {row.more_changes > 0 && (
        <li className="text-fg-muted">
          and {row.more_changes.toLocaleString()} more records
        </li>
      )}
    </ul>
  )
}

/** A run's records, a page at a time: each by name, how it went, how long,
 * what it changed and the last line it printed. Filter by how it ended, sort,
 * and pick one to see what each step took in and gave on it. */
export default function RunRecords({
  runId,
  live,
  selected,
  onSelect,
  action,
}: {
  runId: string
  live: boolean
  selected?: string | null
  onSelect?: (recordId: string | null, name?: string | null) => void
  /** Beside the filter (Run again on failed). */
  action?: React.ReactNode
}) {
  // What changed (and what failed) first; '' is every record.
  const [status, setStatus] = useState(CHANGED)
  const [sort, setSort] = useState('order')
  const [page, setPage] = useState(0)
  const { data, error, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['run-records', runId, status, sort, page],
    queryFn: () =>
      runsApi.records(runId, {
        status: status === CHANGED ? undefined : status,
        changed: status === CHANGED || undefined,
        sort,
        offset: page * RECORDS_PAGE,
        limit: RECORDS_PAGE,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: live ? () => livePoll(4000) : false,
  })
  if (isLoading) return <Spinner />
  if (!data)
    return (
      <div className="flex flex-col items-start gap-2 text-sm">
        <p className="text-fg-muted">Could not read its records.</p>
        <Problem of={error} />
        <Button size="sm" disabled={isFetching} onClick={() => refetch()}>
          Try again
        </Button>
      </div>
    )
  const statuses = Object.entries(data.statuses ?? {})
  const total = statuses.reduce((a, [, n]) => a + n, 0)
  const rows = data.rows ?? []
  const timeColumn: DataTableColumn<RunRecordRow> = {
    key: 'time',
    header: 'Time',
    align: 'right',
    render: (r) => (
      <span className="text-fg-muted">
        {r.seconds != null ? formatElapsed(r.seconds * 1000) : ''}
      </span>
    ),
  }
  // A batch's records have no time of their own: no empty column for them.
  const timed = rows.some((r) => r.seconds != null)
  const changesColumn: DataTableColumn<RunRecordRow> = {
    key: 'changes',
    header: 'Changes',
    // The table sizes to its content: a cap makes long values wrap.
    render: (r) => (
      <div className="max-w-[22rem] whitespace-normal">
        <Changes row={r} />
      </div>
    ),
  }
  // Nothing changed on this page: no column of empty cells.
  const changed = rows.some(changedAny)
  const columns: DataTableColumn<RunRecordRow>[] = [
    {
      key: 'record',
      header: 'Record',
      render: (r) => (
        <span className="flex flex-col">
          {r.record_id ? (
            <Link
              to={`/records/${r.record_id}`}
              className="text-accent hover:underline"
            >
              {r.name || 'Unnamed record'}
            </Link>
          ) : (
            <span className="text-fg-muted">A group of records</span>
          )}
          {r.kind && <span className="text-xs text-fg-muted">{r.kind}</span>}
        </span>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      render: (r) => (
        <Badge variant={STATUS_VARIANT[r.status] ?? 'default'}>
          {stepStatusLabel(r.status)}
        </Badge>
      ),
    },
    ...(timed ? [timeColumn] : []),
    ...(changed ? [changesColumn] : []),
    {
      key: 'said',
      header: 'Said',
      render: (r) =>
        r.error && r.error !== shared ? (
          <span className="block max-w-[16rem] whitespace-normal text-danger [overflow-wrap:anywhere]">
            {r.error}
          </span>
        ) : (
          <span className="block max-w-[16rem] whitespace-normal text-fg-muted [overflow-wrap:anywhere]">
            {r.summary}
          </span>
        ),
    },
  ]
  if (total === 0)
    return <p className="text-sm text-fg-muted">No records yet.</p>
  // The same reason on every failed record is said once, not on each row.
  const reasons = new Set(rows.filter((r) => r.error).map((r) => r.error))
  const failedHere = rows.filter((r) => r.error).length
  const shared = reasons.size === 1 && failedHere > 1 ? [...reasons][0] : null
  const none = status === CHANGED && data.total === 0
  return (
    <div className="flex flex-col gap-2 text-sm">
      <Problem of={error} />
      <div className="flex flex-wrap items-center gap-2">
        {(statuses.length > 1 || data.changed < total) && (
          <Select
            aria-label="Show"
            value={status}
            onValue={(v) => {
              setStatus(v)
              setPage(0)
            }}
          >
            <option value={CHANGED}>
              Changed or failed ({data.changed.toLocaleString()})
            </option>
            <option value="">All {total.toLocaleString()}</option>
            <Options
              of={statuses}
              by={([s, n]) => [
                s,
                `${stepStatusLabel(s)} (${n.toLocaleString()})`,
              ]}
            />
          </Select>
        )}
        {total > 1 && (
          <Select
            aria-label="Sort"
            value={sort}
            onValue={(v) => {
              setSort(v)
              setPage(0)
            }}
          >
            <option value="order">In run order</option>
            <option value="status">Failed first</option>
            <option value="slowest">Slowest first</option>
          </Select>
        )}
        {action}
      </div>
      {shared && (
        <p
          role="note"
          className="rounded-md border border-danger-muted bg-danger-subtle px-3 py-2 text-danger [overflow-wrap:anywhere]"
        >
          {(statuses.find(([s]) => s === 'failed')?.[1] ?? failedHere) ===
          failedHere
            ? `${failedHere === total ? 'Every record' : `${failedHere.toLocaleString()} records`} failed for the same reason: `
            : 'These failed for the same reason: '}
          {shared}
        </p>
      )}
      {none ? (
        <p className="text-fg-muted">Nothing changed.</p>
      ) : (
        <div role="region" aria-label="Records">
          <DataTable
            columns={columns}
            rows={rows}
            getRowId={(r) => `${r.job_id}:${r.record_id ?? ''}`}
            layout="auto"
            dense
            onRowClick={
              onSelect
                ? (r) =>
                    r.record_id &&
                    (r.record_id === selected
                      ? onSelect(null)
                      : onSelect(r.record_id, r.name))
                : undefined
            }
            rowClassName={(r) =>
              r.record_id && r.record_id === selected ? 'bg-accent-subtle' : ''
            }
          />
        </div>
      )}
      {data.total > RECORDS_PAGE && (
        <Pagination
          page={page}
          pageSize={RECORDS_PAGE}
          total={data.total}
          onPage={setPage}
          onPageSize={() => {}}
          pageSizes={[RECORDS_PAGE]}
        />
      )}
    </div>
  )
}
