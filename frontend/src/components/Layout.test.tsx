import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { useNavigate } from 'react-router'
import { fakeServer } from './files/testSupport'
import { clearSlots, register } from '../utils/slots'
import { onNavigate } from '../utils/navigation'
import Layout from './Layout'
import { renderIn } from '../test/render'

afterEach(() => {
  clearSlots()
  delete window.__CIVEX__
  delete window.pywebview
})

function Go() {
  const navigate = useNavigate()
  return (
    <button onClick={() => navigate('/collections?x=1')}>
      go to collections
    </button>
  )
}

function renderLayout(path = '/collections') {
  fakeServer({ '/api/collections': [], '/api/store/transfers': [] })
  renderIn(
    <>
      <Go />
      <Layout>
        <p>the page</p>
      </Layout>
    </>,
    { at: path },
  )
}

describe('the app’s chrome', () => {
  it('is civex’s own by default: top bar, navigation, Settings and footer', () => {
    renderLayout()
    expect(screen.getByText('civex')).toBeInTheDocument()
    expect(
      screen.getByRole('navigation', { name: 'Primary' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByText('Licenses & policies')).toBeInTheDocument()
    expect(screen.getByText('the page')).toBeInTheDocument()
  })

  it('is left to the host when the boot says embedded: only the page remains', () => {
    window.__CIVEX__ = { chrome: 'embedded' }
    renderLayout()
    expect(screen.getByText('the page')).toBeInTheDocument()
    expect(screen.queryByRole('banner')).toBeNull()
    expect(screen.queryByRole('navigation', { name: 'Primary' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Settings' })).toBeNull()
    expect(screen.queryByText('Licenses & policies')).toBeNull()
  })

  it('names the app as the host does, with its logo', () => {
    window.__CIVEX__ = { brand: { name: 'Acme Hub', logo_url: '/logo.svg' } }
    renderLayout()
    expect(screen.getByText('Acme Hub')).toBeInTheDocument()
    expect(screen.queryByText('civex')).toBeNull()
    expect(document.querySelector('img[src="/logo.svg"]')).not.toBeNull()
  })
})

describe('the app.header slot', () => {
  it.each(['full', 'embedded'] as const)(
    'draws the host’s header, told the path, above the page (%s)',
    (chrome) => {
      window.__CIVEX__ = { chrome }
      register('app.header', ({ path }: { path: string }) => (
        <div data-testid="host-header">tabs at {path}</div>
      ))
      renderLayout('/schemas')
      expect(screen.getByTestId('host-header')).toHaveTextContent(
        'tabs at /schemas',
      )
    },
  )
})

describe('route changes', () => {
  it('are told to the host as civex:navigate events, and to extensions', () => {
    renderLayout('/schemas')
    const heard: string[] = []
    const seen: string[] = []
    const off = onNavigate((p) => seen.push(p))
    const listener = (e: Event) =>
      heard.push((e as CustomEvent<{ path: string }>).detail.path)
    window.addEventListener('civex:navigate', listener)
    act(() => screen.getByText('go to collections').click())
    window.removeEventListener('civex:navigate', listener)
    off()
    expect(heard).toEqual(['/collections?x=1'])
    expect(seen).toEqual(['/schemas', '/collections?x=1'])
  })
})

describe('the desktop project menu', () => {
  function desktop() {
    const api = {
      open_project: vi.fn(),
      create_project: vi.fn(),
      browse_folder: vi.fn(),
      open_data_dir: vi.fn(),
      show_start: vi.fn(),
      get_recent: vi.fn(async () => [
        { path: '/work/alpha', name: 'alpha', here: true },
        { path: '/work/beta', name: 'beta', here: false },
        { path: '/old/beta', name: 'beta', here: false },
      ]),
      open_in_new_window: vi.fn(async () => ({ ok: true })),
      open_project_in_new_window: vi.fn(async () => ({
        error: 'not a civex project',
      })),
    }
    window.pywebview = { api }
    return api
  }

  it('is not shown in a browser', () => {
    renderLayout()
    expect(screen.queryByRole('button', { name: /Project/ })).toBeNull()
  })

  it('opens another project, or a recent one, in a new window', async () => {
    const api = desktop()
    renderLayout()
    fireEvent.click(screen.getByRole('button', { name: /Project/ }))
    // Recent projects but this window's own; a shared name says its folder.
    const work = await screen.findByRole('menuitem', { name: /beta \(work\)/ })
    expect(screen.getByRole('menuitem', { name: /beta \(old\)/ })).toBeVisible()
    expect(screen.queryByRole('menuitem', { name: /^alpha/ })).toBeNull()
    fireEvent.click(work)
    expect(api.open_in_new_window).toHaveBeenCalledWith('/work/beta')

    fireEvent.click(screen.getByRole('button', { name: /Project/ }))
    fireEvent.click(
      await screen.findByRole('menuitem', {
        name: 'Open another project in a new window…',
      }),
    )
    expect(api.open_project_in_new_window).toHaveBeenCalled()
    await waitFor(() =>
      expect(screen.getByText('not a civex project')).toBeInTheDocument(),
    )
  })
})

describe('the page', () => {
  it('keeps what is typed in it when the AI panel opens and closes', () => {
    fakeServer({ '/api/collections': [], '/api/store/transfers': [] })
    renderIn(
      <Layout>
        <input aria-label="Notes" />
      </Layout>,
      { at: '/collections' },
    )
    fireEvent.change(screen.getByLabelText('Notes'), {
      target: { value: 'half written' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Ask AI' }))
    expect(
      screen.getByRole('separator', { name: 'Resize AI panel' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Notes')).toHaveValue('half written')
  })

  it('can be reached past the navigation, and takes the focus when it changes', () => {
    renderLayout('/schemas')
    const main = document.querySelector('main')
    fireEvent.click(screen.getByRole('button', { name: 'Skip to the page' }))
    expect(main).toHaveFocus()
    act(() => main!.blur())
    act(() => screen.getByText('go to collections').click())
    expect(main).toHaveFocus()
  })
})
