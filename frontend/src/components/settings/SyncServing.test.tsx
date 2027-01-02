import { describe, it, expect, vi, afterEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SyncServing } from './SyncServing'
import { renderIn } from '../../test/render'
import { json, onFetch } from '../../test/server'

let authority: {
  serving: boolean
  fingerprint: string | null
  devices: Record<string, unknown>[]
  invites: Record<string, unknown>[]
  stores_files?: string
}
let calls: { method: string; path: string; body: unknown }[]
// What `GET /status/features` answers; null: what a local civex answers.
let features: string[] | null = null

function renderCard() {
  calls = []
  onFetch(({ pathname: path }, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method: init?.method ?? 'GET', path, body })
    if (path === '/api/remote/authority' && init?.method === 'PATCH')
      authority = { ...authority, ...body }
    let answer: unknown = authority
    if (path === '/api/status/features')
      answer = features ? { features } : authority
    if (path === '/api/remote/authority/invites') {
      authority = {
        ...authority,
        fingerprint: 'K7QM-29XD',
        invites: [{ name: body.name, created_at: 'now', expires_at: 'later' }],
      }
      answer = { ...authority, invite: 'civex_inv_secret' }
    }
    return json(answer)
  })
  return renderIn(<SyncServing />)
}

afterEach(() => {
  vi.unstubAllGlobals()
  features = null
})

describe('SyncServing', () => {
  it('starts accepting devices, and invites one with a code shown once', async () => {
    authority = { serving: false, fingerprint: null, devices: [], invites: [] }
    renderCard()
    await userEvent.click(
      await screen.findByRole('button', { name: 'Accept devices' }),
    )
    await userEvent.type(
      await screen.findByLabelText('New device'),
      'field laptop',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    expect(await screen.findByText('civex_inv_secret')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('not shown again')
    expect(screen.getByText('K7QM-29XD')).toBeInTheDocument()
    await waitFor(() =>
      expect(
        calls.find((c) => c.path === '/api/remote/authority/invites')?.body,
      ).toEqual({ name: 'field laptop' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() =>
      expect(calls.map((c) => c.path)).toContain(
        '/api/remote/authority/invites/field%20laptop/cancel',
      ),
    )
  })

  it('chooses the files this repo stores', async () => {
    authority = { serving: true, fingerprint: null, devices: [], invites: [] }
    renderCard()
    await userEvent.click(await screen.findByRole('button', { name: 'Images' }))
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({
        stores_files: 'image/*',
      }),
    )
    expect(
      screen.getByText(/Nothing already stored is removed/),
    ).toBeInTheDocument()
  })

  it('revokes a device after asking', async () => {
    authority = {
      serving: true,
      fingerprint: 'K7QM-29XD',
      devices: [
        {
          name: 'phone',
          fingerprint: 'AB12-CD34',
          created_at: 'x',
          last_seen_at: null,
          revoked: false,
        },
      ],
      invites: [],
    }
    renderCard()
    await userEvent.click(await screen.findByRole('button', { name: 'Revoke' }))
    const buttons = screen.getAllByRole('button', { name: 'Revoke' })
    await userEvent.click(buttons[buttons.length - 1])
    await waitFor(() =>
      expect(calls.map((c) => c.path)).toContain(
        '/api/remote/authority/devices/phone/revoke',
      ),
    )
  })
})

describe('devices asking to join', () => {
  it('lists the code and key, and lets one in by name or turns it away', async () => {
    authority = {
      serving: true,
      fingerprint: 'K7QM-29XD',
      devices: [],
      invites: [],
      logins: [
        {
          code: 'ABCD-2345',
          fingerprint: 'AB12-CD34',
          requested_at: '2026-10-12T10:00:00Z',
          expires_at: '2026-10-12T10:15:00Z',
        },
      ],
    } as typeof authority
    renderCard()
    expect(await screen.findByText('ABCD-2345')).toBeInTheDocument()
    expect(screen.getByText('AB12-CD34')).toBeInTheDocument()
    const letIn = screen.getByRole('button', { name: 'Let in' })
    expect(letIn).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Name it'), 'field laptop')
    await userEvent.click(letIn)
    await waitFor(() =>
      expect(
        calls.find(
          (c) => c.path === '/api/remote/authority/logins/ABCD-2345/approve',
        )?.body,
      ).toEqual({ name: 'field laptop' }),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Deny' }))
    await waitFor(() =>
      expect(calls.map((c) => c.path)).toContain(
        '/api/remote/authority/logins/ABCD-2345/deny',
      ),
    )
  })

  it('shows none where the host approves devices on its sign-in page', async () => {
    features = ['accounts', 'settings', 'settings_devices', 'hosted_signin']
    authority = {
      serving: true,
      fingerprint: 'K7QM-29XD',
      devices: [
        {
          name: 'phone',
          fingerprint: 'EF56-GH78',
          last_seen_at: null,
          revoked: false,
          may_publish: false,
        },
      ],
      invites: [],
      logins: [
        {
          code: 'ABCD-2345',
          fingerprint: 'AB12-CD34',
          requested_at: '2026-10-12T10:00:00Z',
          expires_at: '2026-10-12T10:15:00Z',
        },
      ],
    } as typeof authority
    renderCard()
    expect(await screen.findByText('phone')).toBeInTheDocument()
    await waitFor(() =>
      expect(calls.map((c) => c.path)).toContain('/api/status/features'),
    )
    await waitFor(() =>
      expect(screen.queryByText('ABCD-2345')).not.toBeInTheDocument(),
    )
    expect(screen.queryByRole('button', { name: 'Let in' })).toBeNull()
  })

  it('keeps both of two kinds of file chosen one right after the other', async () => {
    authority = { serving: true, fingerprint: null, devices: [], invites: [] }
    const saves: unknown[] = []
    renderCard()
    const server = globalThis.fetch
    onFetch((url, init) => {
      if (init?.method !== 'PATCH') return server(String(url), init)
      saves.push(JSON.parse(String(init.body)))
      return new Promise<Response>(() => {}) // not answered yet
    })
    await userEvent.click(await screen.findByRole('button', { name: 'Images' }))
    await userEvent.click(screen.getByRole('button', { name: 'Audio' }))
    await waitFor(() =>
      expect(saves).toEqual([
        { stores_files: 'image/*' },
        { stores_files: 'image/*,audio/*' },
      ]),
    )
  })

  it('says when the invite could not be copied', async () => {
    authority = { serving: true, fingerprint: null, devices: [], invites: [] }
    // There is no clipboard here, as on a page not served securely.
    renderCard()
    await userEvent.type(await screen.findByLabelText('New device'), 'laptop')
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Copy' }))
    expect(await screen.findByText(/Couldn’t copy it/)).toBeInTheDocument()
  })
})
