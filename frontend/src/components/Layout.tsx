import { useIsDesktop } from '../hooks/useIsDesktop'
import { useDesktopZoomKeys } from '../hooks/useUiSize'
import {
  type ComponentType,
  type ReactNode,
  type RefObject,
  type KeyboardEvent as ReactKeyboardEvent,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { NavLink, useLocation, useNavigationType } from 'react-router'
import { useFeatures } from '../hooks/useFeatures'
import { offered } from '../utils/features'
import { useStored } from '../hooks/useStored'
import { useUISettings } from '../hooks/useUISettings'
import { useRefreshOnSync, useRemoteStatus } from '../hooks/useRemote'
import { useDesktopKeys } from '../hooks/useDesktopKeys'
import { syncButtonState } from '../utils/syncState'
import { useManualSync } from '../hooks/useSyncToasts'
import { useFrequentCollections } from '../hooks/useFrequentCollections'
import { useDialogA11y } from '../hooks/useDialogA11y'
import { PinnedNav } from './PinnedNav'
import { CommandPalette } from './CommandPalette'
import { TaskStatusBar } from './status/TaskStatusBar'
import AiAttestationGate from './ai/AiAttestationGate'
import AiPanel from './ai/AiPanel'
import { useToast } from './ui/ToastProvider'
import { healthApi } from '../api/health'
import { Button } from './ui/Button'
import { IconButton } from './ui/IconButton'
import { Menu as Dropdown, type MenuEntry } from './ui/Menu'
import {
  basePath,
  brand,
  focusedElement,
  isEmbedded,
  isMounted,
} from '../utils/host'
import { keep, kept } from '../utils/kept'
import { errorMessage } from '../lib/errors'
import { FullLogo } from './Logo'
import { useNavigationEvents } from '../hooks/useNavigationEvents'
import { UploadPanel } from './uploads/UploadPanel'
import { Slot } from './host/Slot'
import { HostProject } from './host/HostProject'
import {
  RefreshCw,
  Sparkles,
  Settings,
  ExternalLink,
  FolderOpen,
  FolderPlus,
  FolderInput,
  Folder,
  FolderTree,
  BookMarked,
  ChevronDown,
  LayoutGrid,
  House,
  Database,
  Workflow,
  ListChecks,
  BarChart3,
  SquareTerminal,
  HeartPulse,
  PanelLeftClose,
  PanelLeftOpen,
  Menu,
  X,
  Search,
  History,
  AppWindow,
} from './ui/icons'

declare global {
  interface Window {
    pywebview?: {
      api: {
        open_project: () => Promise<{ ok?: boolean; error?: string } | null>
        create_project: () => Promise<{ ok?: boolean; error?: string } | null>
        browse_folder: () => Promise<{ path: string | null }>
        open_data_dir: () => Promise<{ ok?: boolean; error?: string }>
        show_start: () => Promise<{ ok?: boolean }>
        get_recent: () => Promise<RecentProject[]>
        open_in_new_window: (path: string) => Promise<WindowResult>
        open_project_in_new_window: () => Promise<WindowResult | null>
      }
    }
  }
}

/** A project in the desktop app's recent list; `here` is the one this window
 * shows. */
export type RecentProject = { path: string; name: string; here?: boolean }
type WindowResult = { ok?: boolean; focused?: boolean; error?: string }
/** What the desktop app says of something it was asked to do; nothing when
 * the person closed its folder picker. */
type DesktopAnswer = { error?: string } | null | undefined

/** The desktop project menu's "open in a new window" rows: another project
 * from a folder, then each recent project but this window's own. A name two
 * recent projects share says which folder each is in. */
function newWindowItems(
  recent: RecentProject[],
  ask: (call: () => Promise<DesktopAnswer>) => void,
): MenuEntry[] {
  const api = () => window.pywebview!.api
  const others = recent.filter((r) => !r.here)
  const named = (r: RecentProject) =>
    others.filter((o) => o.name === r.name).length > 1
      ? `${r.name} (${r.path.split(/[\\/]/).slice(-2, -1)[0] ?? r.path})`
      : r.name
  return [
    {
      label: 'Open another project in a new window…',
      icon: AppWindow,
      onClick: () => ask(() => api().open_project_in_new_window()),
    },
    ...(others.length
      ? [
          { heading: 'Open in a new window' },
          ...others.map((r) => ({
            label: named(r),
            hint: r.path,
            onClick: () => ask(() => api().open_in_new_window(r.path)),
          })),
        ]
      : []),
  ]
}

// pywebview runs inside a native shell, so navigator.platform reflects the
// host OS reliably enough to pick the right verb for each platform's file manager.
function fileManagerLabel(): string {
  const platform = typeof navigator !== 'undefined' ? navigator.platform : ''
  if (/Mac/i.test(platform)) return 'Reveal in Finder'
  if (/Win/i.test(platform)) return 'Show in Explorer'
  return 'Open data folder'
}

const NAV_COLLAPSED_KEY = 'civex-nav-collapsed'

// The breakpoint at which the persistent rail gives way to a drawer (not one
// of Tailwind's default steps) is written out as the literal `min-[900px]:`
// variant at each call site below — Tailwind's static scanner extracts class
// candidates from the source text itself, so building the variant from a JS
// constant at runtime would leave the styles ungenerated.

function readCollapsed(): boolean {
  return typeof window !== 'undefined' && kept(NAV_COLLAPSED_KEY) === '1'
}

/** The page an address is of: a workflow's parts (`/workflows/x/steps/2`) are
 * one page, so moving between them is not going somewhere else. */
const pageOf = (pathname: string) =>
  pathname.replace(/^(\/workflows\/[^/]+)\/.*$/, '$1')

const isBody = (el: Element | null) => !el || el === document.body

/** What a browser does when a page loads, for one that changes in place: the
 * new page starts at its top (or, going back, where it was left), the keyboard
 * starts from it rather than from a link that is gone, and its name is read
 * out. Returns the name to say. */
function useNewPage(main: RefObject<HTMLElement | null>, mounted: boolean) {
  const { key, pathname } = useLocation()
  const how = useNavigationType()
  const page = pageOf(pathname)
  const last = useRef({ key, page })
  const left = useRef(new Map<string, number>())
  const [name, setName] = useState('')

  useEffect(() => {
    const el = main.current
    if (!el || mounted) return
    const onScroll = () => left.current.set(last.current.key, el.scrollTop)
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [main, mounted])

  useLayoutEffect(() => {
    const same = last.current.page === page
    last.current = { key, page }
    const el = main.current
    // Mounted in a host's page, the scrolling and the focus are the host's.
    if (!el || mounted) return
    if (same) {
      left.current.set(key, el.scrollTop)
      return
    }
    el.scrollTo?.({ top: how === 'POP' ? (left.current.get(key) ?? 0) : 0 })
    const at = focusedElement()
    if (isBody(at) || at?.closest('[data-chrome]'))
      el.focus({ preventScroll: true })
  }, [key, page, how, main, mounted])

  const first = useRef(page)
  useEffect(() => {
    if (first.current === page) return
    first.current = ''
    // Once the page has said what it is called.
    const timer = setTimeout(() => setName(document.title), 700)
    return () => clearTimeout(timer)
  }, [page])
  return name
}

const AI_LEAST = 260
const AI_MOST = 900

/** The AI panel beside the page, with a divider to drag (or the arrow keys);
 * under the page on a narrow screen, where side by side leaves neither room.
 * The page itself is not inside anything of this: opening the panel must
 * leave it, and what is typed in it, as it was. */
function AiDock({ children }: { children: ReactNode }) {
  const [width, setWidth] = useStored('civex-ai-width', 420)
  const drag = useRef<{ x: number; width: number } | null>(null)
  const clamp = (w: number) =>
    Math.round(Math.min(AI_MOST, Math.max(AI_LEAST, w)))
  const shown = clamp(width)

  function onKeyDown(e: ReactKeyboardEvent) {
    // The panel is on the right: left makes it wider.
    const step = e.shiftKey ? 64 : 16
    if (e.key === 'ArrowLeft') setWidth(clamp(shown + step))
    else if (e.key === 'ArrowRight') setWidth(clamp(shown - step))
    else if (e.key === 'Home') setWidth(AI_LEAST)
    else if (e.key === 'End') setWidth(AI_MOST)
    else return
    e.preventDefault()
  }

  return (
    <>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize AI panel"
        aria-valuenow={shown}
        aria-valuemin={AI_LEAST}
        aria-valuemax={AI_MOST}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, width: shown }
          e.currentTarget.setPointerCapture?.(e.pointerId)
        }}
        onPointerMove={(e) => {
          if (drag.current)
            setWidth(clamp(drag.current.width + drag.current.x - e.clientX))
        }}
        onPointerUp={() => (drag.current = null)}
        onPointerCancel={() => (drag.current = null)}
        className="hidden w-1.5 shrink-0 cursor-col-resize touch-none bg-border transition-colors hover:bg-accent focus-visible:bg-accent focus-visible:outline-2 focus-visible:outline-accent min-[900px]:block"
      />
      <div
        className="h-1/2 min-h-0 shrink-0 border-t border-border min-[900px]:h-auto min-[900px]:w-[var(--ai)] min-[900px]:max-w-[60%] min-[900px]:border-t-0"
        style={{ ['--ai' as string]: `${shown}px` }}
      >
        {children}
      </div>
    </>
  )
}

interface NavItemDef {
  to: string
  label: string
  /** The server feature this item is part of (`utils/features`); shown only
   * when the server offers it. */
  feature?: string
  icon: ComponentType<{
    size?: number
    className?: string
    'aria-hidden'?: boolean | 'true'
  }>
}

interface NavGroupDef {
  heading: string
  items: NavItemDef[]
  // De-emphasized groups are setup-time or power-user surfaces a
  // first-time researcher doesn't need on day one (Structure, Advanced) —
  // as opposed to the everyday surfaces (Data, Automation).
  secondary?: boolean
}

const navGroups: NavGroupDef[] = [
  {
    heading: 'Data',
    items: [
      { to: '/collections', label: 'Collections', icon: LayoutGrid },
      {
        to: '/import-files',
        label: 'Import files',
        icon: FolderInput,
        feature: 'server_path_import',
      },
      // Every record with a thread not yet resolved: All records, filtered.
      { to: '/exports', label: 'Exports', icon: FolderTree },
      {
        to: '/releases',
        label: 'Releases',
        icon: BookMarked,
        feature: 'releases',
      },
      { to: '/activity', label: 'Activity', icon: History },
    ],
  },
  {
    heading: 'Insights',
    items: [{ to: '/analytics', label: 'Analytics', icon: BarChart3 }],
  },
  {
    heading: 'Structure',
    items: [{ to: '/schemas', label: 'Schemas', icon: Database }],
    secondary: true,
  },
  {
    heading: 'Automation',
    items: [
      {
        to: '/workflows',
        label: 'Workflows',
        icon: Workflow,
        feature: 'workflows',
      },
      {
        to: '/runs',
        label: 'Runs',
        icon: ListChecks,
        feature: 'runs',
      },
    ],
  },
  {
    heading: 'Advanced',
    items: [
      { to: '/health', label: 'Health', icon: HeartPulse },
      {
        to: '/terminal',
        label: 'Terminal',
        icon: SquareTerminal,
        feature: 'terminal',
      },
    ],
    secondary: true,
  },
]

const settingsNavItem: NavItemDef = {
  to: '/settings',
  label: 'Settings',
  icon: Settings,
  feature: 'settings',
}

function NavItem({
  to,
  label,
  icon: Icon,
  collapsed,
  secondary,
  indent,
  onNavigate,
}: NavItemDef & {
  collapsed: boolean
  secondary?: boolean
  /** A shortcut nested under its parent item. */
  indent?: boolean
  onNavigate?: () => void
}) {
  const location = useLocation()
  // An item that is a filtered address is where you are only when the
  // address asks the same; others go by the page.
  const query = to.includes('?') ? to.slice(to.indexOf('?')) : null
  const here = (isActive: boolean) =>
    isActive && (query === null || location.search === query)
  return (
    <NavLink
      to={to}
      onClick={onNavigate}
      title={collapsed ? label : undefined}
      aria-label={collapsed ? label : undefined}
      className={({ isActive }) =>
        `flex items-center gap-3 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
          collapsed ? 'justify-center px-0' : indent ? 'pl-8' : ''
        } ${
          here(isActive)
            ? 'bg-accent-subtle text-accent'
            : secondary
              ? 'text-fg-subtle hover:bg-canvas-inset hover:text-fg'
              : 'text-fg-muted hover:bg-canvas-inset hover:text-fg'
        }`
      }
    >
      <Icon size={18} className="shrink-0" aria-hidden="true" />
      {!collapsed && <span className="truncate">{label}</span>}
    </NavLink>
  )
}

function NavGroupHeading({
  children,
  secondary,
}: {
  children: ReactNode
  secondary?: boolean
}) {
  return (
    <div
      className={`px-3 pb-1 pt-4 mt-2 text-xs font-semibold uppercase tracking-wider first:pt-0 text-fg-subtle ${
        secondary ? 'opacity-70' : ''
      }`}
    >
      {children}
    </div>
  )
}

/** The collections opened most often, nested under "Collections". */
function FrequentCollections({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean
  onNavigate?: () => void
}) {
  const frequent = useFrequentCollections(5)
  return (
    <>
      {frequent.map((c) => (
        <NavItem
          key={c.id}
          to={`/collections/${c.id}`}
          label={c.name}
          icon={Folder}
          collapsed={collapsed}
          indent
          onNavigate={onNavigate}
        />
      ))}
    </>
  )
}

/** Where to go, with Settings at the foot. */
function NavGroups({
  collapsed,
  showAdvanced,
  onNavigate,
}: {
  collapsed: boolean
  showAdvanced: boolean
  onNavigate?: () => void
}) {
  const features = useFeatures()
  const groups = navGroups
    .filter((group) => showAdvanced || group.heading !== 'Advanced')
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => offered(features, item)),
    }))
    .filter((group) => group.items.length > 0)
  return (
    <>
      <div className="flex flex-col">
        <PinnedNav collapsed={collapsed} onNavigate={onNavigate} />
        {groups.map((group) => (
          <div key={group.heading}>
            {!collapsed && (
              <NavGroupHeading secondary={group.secondary}>
                {group.heading}
              </NavGroupHeading>
            )}
            <div className="flex flex-col gap-1">
              {group.items.map((item) => (
                <div key={item.to} className="flex flex-col gap-1">
                  <NavItem
                    {...item}
                    collapsed={collapsed}
                    secondary={group.secondary}
                    onNavigate={onNavigate}
                  />
                  {item.to === '/collections' && (
                    <FrequentCollections
                      collapsed={collapsed}
                      onNavigate={onNavigate}
                    />
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      <div className="flex-1" />
      {offered(features, settingsNavItem) && (
        <div className="flex flex-col gap-1 pt-2 border-t border-border-muted">
          {!collapsed && <NavGroupHeading>Settings</NavGroupHeading>}
          <NavItem
            {...settingsNavItem}
            collapsed={collapsed}
            onNavigate={onNavigate}
          />
        </div>
      )}
    </>
  )
}

/** The top-bar sync button, once the project follows an authority. It says
 * whether a sync is needed (changes to send, a failure, conflicts to review) or
 * when it last synced, and pressing it syncs and refreshes what is on screen. */
function SyncButton() {
  const { data } = useRemoteStatus()
  const { request, spinning } = useManualSync()
  // A hosted authority is what devices follow; it follows nothing itself.
  if (!data?.configured || data.serving) return null
  const state = syncButtonState(data, spinning)
  const busy = state.tone === 'busy'
  return (
    <Button
      variant={state.tone === 'ok' || busy ? 'nav' : 'navActive'}
      size="sm"
      disabled={busy}
      onClick={() => request()}
    >
      <RefreshCw size={14} className={busy ? 'animate-spin' : ''} />
      {state.label}
    </Button>
  )
}

export default function Layout({ children }: { children: ReactNode }) {
  useRefreshOnSync()
  useNavigationEvents()
  useDesktopKeys()
  useDesktopZoomKeys()
  const isDesktop = useIsDesktop()
  const [recent, setRecent] = useState<RecentProject[]>([])
  const [aiOpen, setAiOpen] = useState(false)
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const drawerWrapperRef = useRef<HTMLDivElement>(null)
  const drawerRef = useRef<HTMLDivElement>(null)
  const drawerTitleId = useId()
  const toast = useToast()
  // A host that draws its own chrome (`utils/host`) leaves civex the page.
  const embedded = isEmbedded()
  // Mounted in a host's page (`embed.tsx`): the page scrolls, not the app.
  const mounted = isMounted()
  const { name: brandName, logo_url: brandLogo } = brand()
  const location = useLocation()
  const mainRef = useRef<HTMLElement>(null)
  const pageName = useNewPage(mainRef, mounted)

  /** Asks the desktop app for something, and says why it could not. */
  const askDesktop = async (call: () => Promise<DesktopAnswer>) => {
    try {
      const answer = await call()
      if (answer?.error) toast.error(answer.error)
    } catch (error) {
      toast.error(errorMessage(error))
    }
  }

  // The last run of this server ended without stopping cleanly: said once.
  const askedLastRun = useRef(false)
  useEffect(() => {
    if (embedded || askedLastRun.current) return
    askedLastRun.current = true
    healthApi
      .lastRun()
      .then((r) => {
        if (r.ended_unexpectedly_at)
          toast.info(
            `Civex stopped unexpectedly last time, at ${new Date(r.ended_unexpectedly_at).toLocaleString()}.`,
          )
      })
      .catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const { data: uiSettings } = useUISettings()
  const showAdvanced = uiSettings?.show_advanced ?? false
  const features = useFeatures()

  useDialogA11y({
    open: drawerOpen,
    onClose: closeDrawer,
    rootRef: drawerWrapperRef,
    dialogRef: drawerRef,
  })

  // Widened past the breakpoint (a tablet turned round) the drawer is no longer
  // drawn: left open, it would keep the whole page inert with nothing to close.
  useEffect(() => {
    if (!drawerOpen) return
    const onResize = () => {
      if (window.innerWidth >= 900) setDrawerOpen(false)
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [drawerOpen])

  // Ctrl/Cmd+K opens the jump-to palette from anywhere (and closes it again).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Taken already: Ctrl+K in a code editor on a Mac cuts to the line's end.
      if (e.defaultPrevented) return
      if (
        (e.ctrlKey || e.metaKey) &&
        !e.shiftKey &&
        !e.altKey &&
        e.key.toLowerCase() === 'k'
      ) {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function closeDrawer() {
    setDrawerOpen(false)
  }

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev
      keep(NAV_COLLAPSED_KEY, next ? '1' : '0')
      return next
    })
  }

  return (
    <div className={mounted ? 'flex flex-col' : 'h-dvh flex flex-col'}>
      {!embedded && (
        <Button
          size="sm"
          onClick={() => mainRef.current?.focus()}
          className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:px-3 focus:py-1.5"
        >
          Skip to the page
        </Button>
      )}
      {!mounted && (
        <div role="log" aria-live="polite" className="sr-only">
          {pageName}
        </div>
      )}
      {/* The host's own header and tabs, when it registered any. */}
      <Slot
        name="app.header"
        props={{ path: location.pathname + location.search }}
      />
      {/* Top bar — always dark regardless of theme, so it needs its own
          border to stay visible against a dark-theme canvas instead of
          blending into it. Global actions only; section navigation lives
          in the left rail below. */}
      {!embedded && (
        <header
          data-chrome
          className="shrink-0 bg-nav-bg border-b border-nav-border px-4 py-2.5 flex flex-wrap items-center gap-x-3 gap-y-2"
        >
          <IconButton
            icon={Menu}
            variant="nav"
            onClick={() => setDrawerOpen(true)}
            aria-label="Open navigation"
            className="min-[900px]:hidden"
          />

          <NavLink
            to="/"
            className="text-nav-fg font-semibold text-base tracking-tight"
          >
            {brandLogo ? (
              <img src={brandLogo} alt="" className="mr-2 inline h-5 w-auto" />
            ) : brandName.toLowerCase() === 'civex' ? (
              <>
                <FullLogo className="inline h-6 align-middle" />
                <span className="sr-only">{brandName}</span>
              </>
            ) : null}
            {(brandLogo || brandName.toLowerCase() !== 'civex') && brandName}
          </NavLink>

          <HostProject />

          <Button
            variant="nav"
            size="sm"
            onClick={() => setPaletteOpen(true)}
            aria-keyshortcuts="Control+K Meta+K"
          >
            <Search size={14} aria-hidden="true" />
            {/* On a phone only the icons: the bar has no room for the words. */}
            <span className="max-sm:sr-only">Jump to</span>
            <kbd className="ml-1 hidden rounded-md border border-nav-border px-1 text-xs sm:inline">
              Ctrl K
            </kbd>
          </Button>

          <SyncButton />

          {offered(features, { feature: 'ai' }) && (
            <Button
              variant={aiOpen ? 'navActive' : 'nav'}
              size="sm"
              aria-pressed={aiOpen}
              onClick={() => setAiOpen((o) => !o)}
            >
              <Sparkles size={14} aria-hidden="true" />
              <span className="max-sm:sr-only">Ask AI</span>
            </Button>
          )}

          {isDesktop && (
            <>
              <div className="h-5 w-px bg-nav-border" aria-hidden="true" />
              <Dropdown
                align="left"
                items={[
                  {
                    label: 'Start screen',
                    icon: House,
                    onClick: () =>
                      void askDesktop(async () => {
                        await window.pywebview!.api.show_start()
                        return null
                      }),
                  },
                  { separator: true },
                  {
                    label: 'Open project',
                    icon: FolderOpen,
                    onClick: () =>
                      void askDesktop(() =>
                        window.pywebview!.api.open_project(),
                      ),
                  },
                  {
                    label: 'New project',
                    icon: FolderPlus,
                    onClick: () =>
                      void askDesktop(() =>
                        window.pywebview!.api.create_project(),
                      ),
                  },
                  ...newWindowItems(recent, (call) => void askDesktop(call)),
                  { separator: true },
                  {
                    label: fileManagerLabel(),
                    icon: Folder,
                    onClick: () =>
                      void askDesktop(() =>
                        window.pywebview!.api.open_data_dir(),
                      ),
                  },
                ]}
                wide
                trigger={({ open, toggle }) => (
                  <Button
                    variant="nav"
                    size="sm"
                    onClick={() => {
                      if (!open)
                        void window
                          .pywebview!.api.get_recent()
                          .then((r) => setRecent(r ?? []))
                          .catch(() => setRecent([]))
                      toggle()
                    }}
                  >
                    <Folder size={14} />
                    Project
                    <ChevronDown size={14} />
                  </Button>
                )}
              />
            </>
          )}
        </header>
      )}

      <div className="flex-1 flex min-h-0">
        {/* Persistent left nav, collapsible to an icon rail. Hidden below
            the drawer breakpoint in favour of the off-canvas nav rendered
            further down. */}
        {!embedded && (
          <nav
            aria-label="Primary"
            data-chrome
            className={`hidden min-[900px]:flex shrink-0 flex-col overflow-y-auto border-r border-border bg-canvas-subtle py-3 ${
              collapsed ? 'w-16 px-2' : 'w-56 px-3'
            }`}
          >
            <div
              className={`flex pb-5 ${collapsed ? 'justify-center' : 'justify-end'}`}
            >
              <IconButton
                icon={collapsed ? PanelLeftOpen : PanelLeftClose}
                aria-label={
                  collapsed ? 'Expand navigation' : 'Collapse navigation'
                }
                onClick={toggleCollapsed}
              />
            </div>
            <NavGroups collapsed={collapsed} showAdvanced={showAdvanced} />
          </nav>
        )}

        {/* Off-canvas nav drawer for narrow viewports. */}
        {drawerOpen && !embedded && (
          <div
            ref={drawerWrapperRef}
            className="fixed inset-0 z-40 min-[900px]:hidden"
          >
            <div
              className="absolute inset-0 bg-overlay-scrim"
              onClick={closeDrawer}
            />
            <div
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-labelledby={drawerTitleId}
              tabIndex={-1}
              className="absolute inset-y-0 left-0 w-64 max-w-[80vw] overflow-y-auto bg-canvas border-r border-border shadow-lg flex flex-col py-3 px-3 focus:outline-none"
            >
              <div className="flex items-center justify-between pb-2">
                <span
                  id={drawerTitleId}
                  className="text-sm font-semibold text-fg px-1"
                >
                  Navigation
                </span>
                <IconButton
                  icon={X}
                  aria-label="Close navigation"
                  onClick={closeDrawer}
                />
              </div>
              <NavGroups
                collapsed={false}
                showAdvanced={showAdvanced}
                onNavigate={closeDrawer}
              />
            </div>
          </div>
        )}

        {/* Page content — its own scroll container, independent of the nav
            rail and top bar. The AI panel opens beside it (instead of over
            it), so both stay usable at once. <main> is always this one
            element: drawn in another place when the panel opens, the page
            would start again and lose what was typed in it.
            It is `relative`: the scroll area is then what anything absolutely
            positioned in a page is placed against (a visually hidden input,
            say), so it lengthens this area, never the window, which must not
            scroll. */}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col min-[900px]:flex-row">
          <main
            ref={mainRef}
            tabIndex={-1}
            className={`relative min-w-0 flex-1 focus:outline-none ${mounted ? '' : 'min-h-0 overflow-y-auto'}`}
          >
            <div className="max-w-[var(--content-max,1600px)] mx-auto px-[var(--content-pad,1.5rem)] py-6">
              {children}
            </div>
          </main>
          {aiOpen && (
            <AiDock>
              <AiAttestationGate open={aiOpen} onClose={() => setAiOpen(false)}>
                <AiPanel onClose={() => setAiOpen(false)} />
              </AiAttestationGate>
            </AiDock>
          )}
        </div>
      </div>

      {/* Anything going on in the background (file moves, workflow runs, a
          pause), live, with a way to act on it. Renders nothing when idle. */}
      <TaskStatusBar />

      {/* Every file being added, from any form: the one place to watch,
          stop or retry them. Renders nothing when there are none. */}
      <UploadPanel />

      {/* Footer */}
      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} />}

      {!embedded && (
        <footer
          data-chrome
          className="shrink-0 border-t border-border bg-canvas px-6 py-3 flex items-center justify-center gap-4"
        >
          <NavLink
            to="/legal"
            className="text-xs text-fg-muted hover:text-fg hover:underline"
          >
            Licenses &amp; policies
          </NavLink>
          <a
            href={`${basePath()}/docs`}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-xs text-fg-muted hover:text-fg hover:underline"
          >
            API docs <ExternalLink size={12} aria-hidden="true" />
          </a>
        </footer>
      )}
    </div>
  )
}
