import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import RetentionSection from './RetentionSection'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'

let settings: Record<string, unknown>
let report: Record<string, unknown>
let purged: number
let calls: {
  method: string
  path: string
  body: Record<string, unknown> | undefined
}[]

const emptyReport = {
  dry_run: true,
  deleted_records: 0,
  deleted_collections: 0,
  deleted_schemas: 0,
  skipped: [],
  audit_entries: 0,
  audit_batches: 0,
  audit_kept_restorable: 0,
  audit_kept_unsynced: 0,
  runs: 0,
  run_steps: 0,
  anything: false,
}

beforeEach(() => {
  settings = {
    purge_after_days: 30,
    auto_purge_deleted: false,
    audit_days: null,
    run_days: null,
    values_days: 365,
  }
  report = emptyReport
  purged = 0
  calls = []
  onFetch((url, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method: init?.method ?? 'GET', path: url.pathname, body })
    if (url.pathname === '/api/settings/retention') {
      if (init?.method === 'PATCH') settings = { ...settings, ...body }
      return json(settings)
    }
    if (url.pathname === '/api/retention/purged-history')
      return json({ dry_run: body.dry_run, entries: purged })
    if (url.pathname === '/api/retention/run')
      return json({ ...report, dry_run: body.dry_run })
    return json({})
  })
})

afterEach(() => vi.unstubAllGlobals())

function renderSection() {
  return renderIn(<RetentionSection />)
}

describe('RetentionSection', () => {
  it('starts as keep-forever for history and runs, so there is nothing to apply', async () => {
    settings.values_days = null
    renderSection()
    expect(await screen.findByText('Change history')).toBeInTheDocument()
    expect(
      screen.getByRole('checkbox', { name: 'Keep history forever' }),
    ).toBeChecked()
    expect(
      screen.getByRole('checkbox', { name: 'Keep runs and logs forever' }),
    ).toBeChecked()
    expect(screen.getByRole('button', { name: /Clean up now/ })).toBeDisabled()
  })

  it('saves a period, and forever as null', async () => {
    renderSection()
    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Keep history forever' }),
    )
    const days = screen.getByLabelText('Keep history for (days), days')
    await userEvent.clear(days)
    await userEvent.type(days, '365')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      const patch = calls.find((c) => c.method === 'PATCH')!
      expect(patch.body).toMatchObject({
        audit_days: 365,
        run_days: null,
        auto_purge_deleted: false,
        purge_after_days: 30,
      })
    })
  })

  it('keeps the details of changes for a year unless told otherwise', async () => {
    renderSection()
    expect(
      await screen.findByLabelText('Keep details of changes for (days), days'),
    ).toHaveValue(365)
    await userEvent.click(
      screen.getByRole('checkbox', { name: 'Keep details forever' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => {
      const patch = calls.find((c) => c.method === 'PATCH')!
      expect(patch.body).toMatchObject({ values_days: null, audit_days: null })
    })
  })

  it('refuses a nonsense period', async () => {
    renderSection()
    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Keep history forever' }),
    )
    const days = screen.getByLabelText('Keep history for (days), days')
    await userEvent.clear(days)
    await userEvent.type(days, '0')
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('previews a clean-up by date before anything is removed', async () => {
    report = {
      ...emptyReport,
      audit_entries: 1200,
      audit_kept_restorable: 3,
      anything: true,
    }
    renderSection()
    const preview = await screen.findByRole('button', { name: 'Preview…' })
    expect(preview).toBeDisabled()
    await userEvent.type(
      screen.getByLabelText('Change history before'),
      '2026-01-01',
    )
    await userEvent.click(preview)

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Change history removed: 1,200 entries')
    expect(dialog).toHaveTextContent('3 older history entries kept')
    const run = calls.filter((c) => c.path === '/api/retention/run')
    expect(run).toHaveLength(1)
    expect(run[0].body).toMatchObject({ dry_run: true })
    expect(run[0].body!.audit_before).toMatch(/^2026-01-01T|^2025-12-31T/)
    expect(run[0].body!.deleted_before).toBeNull()
  })

  it('removes only after "delete" is typed', async () => {
    report = { ...emptyReport, runs: 40, run_steps: 90, anything: true }
    renderSection()
    await userEvent.type(
      await screen.findByLabelText('Workflow runs before'),
      '2026-01-01',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Preview…' }))
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByRole('button', {
      name: 'Delete for good',
    })
    expect(confirm).toBeDisabled()
    await userEvent.type(within(dialog).getByRole('textbox'), 'delete')
    expect(confirm).toBeEnabled()
    await userEvent.click(confirm)
    await waitFor(() => {
      const real = calls.filter(
        (c) => c.path === '/api/retention/run' && c.body?.dry_run === false,
      )
      expect(real).toHaveLength(1)
    })
  })

  it('says so when nothing is old enough', async () => {
    renderSection()
    await userEvent.type(
      await screen.findByLabelText('Change history before'),
      '2026-01-01',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Preview…' }))
    expect(
      await screen.findByText('Nothing is old enough to remove.'),
    ).toBeInTheDocument()
  })

  it('says nothing about leftover history when there is none', async () => {
    renderSection()
    await screen.findByText('Change history')
    expect(
      screen.queryByText(/History of permanently deleted records/),
    ).toBeNull()
  })

  it('offers to delete leftover history of purged records, after counting it', async () => {
    purged = 12
    renderSection()
    expect(
      await screen.findByText('History of permanently deleted records'),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/12 history entries still hold/),
    ).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: /Delete that history/ }),
    )
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByRole('button', {
      name: 'Delete history',
    })
    expect(confirm).toBeDisabled()
    await userEvent.type(within(dialog).getByRole('textbox'), 'delete')
    await userEvent.click(confirm)
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.path === '/api/retention/purged-history' &&
            c.body?.dry_run === false,
        ),
      ).toBe(true),
    )
  })

  it('says why it could not be saved, keeping what was chosen', async () => {
    const server = globalThis.fetch
    onFetch((url, init) =>
      init?.method === 'PATCH'
        ? json({ detail: 'The project is being moved.' }, 503)
        : server(String(url), init),
    )
    renderSection()
    await userEvent.click(
      await screen.findByRole('checkbox', { name: 'Keep history forever' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(
      await screen.findByText('The project is being moved.'),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('checkbox', { name: 'Keep history forever' }),
    ).not.toBeChecked()
  })

  it('says when the settings could not be read', async () => {
    onFetch(() => json({ detail: 'The project is being moved.' }, 503))
    renderSection()
    expect(
      await screen.findByText('The project is being moved.'),
    ).toBeInTheDocument()
  })
})
