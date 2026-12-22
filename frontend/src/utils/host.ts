/** Where this app is served and what the page that served it said: the one
 * place the app learns it may not be alone at `/`.
 *
 * `civex serve` serves the app at `/` and says nothing more. A host that
 * serves many projects (the hub) serves the same build at a path of its own,
 * `/p/<owner>/<project>/`, by writing it into the page's `<base href>`, and
 * may put a boot object in `window.__CIVEX__` (`server/app_page.py` renders
 * both). Everything the app requests or links to is under that path, and
 * what it keeps in the browser is kept per project. */

/** What a host may say before the app starts. Who the person is and what they
 * may do are not here: those are `GET /me`, asked like any other data. */
export interface Boot {
  /** Where to send a person whose session has ended (a 401). */
  login_url?: string | null
  /** ES modules to load; each registers components into named slots
   * (`utils/slots.ts`). */
  extensions?: string[]
  /** `"embedded"`: the host draws the page's chrome (header, tabs, navigation)
   * and civex draws only the page: no top bar, footer, left rail or Settings
   * item. Anything else, or nothing, is civex's own chrome. */
  chrome?: 'full' | 'embedded'
  /** CSS custom properties to set on `:root`, by name (`--color-accent`):
   * the host's colours for the app (see `index.css` for the tokens).
   * `--content-max` and `--content-pad` set the page content's width and
   * side padding (default `1600px`, `1.5rem`), to line it up with a host's. */
  theme?: Record<string, string>
  /** For a mounted app (`embed.tsx`): the colour scheme the host is drawn in,
   * so the app's own light/dark tokens (the ones `theme` does not set) match.
   * Left out, it follows the browser's. */
  scheme?: 'light' | 'dark'
  /** What to call the app and where its logo is, in place of "civex". */
  brand?: { name?: string; logo_url?: string }
  /** Where changes to a release are sent (its details, formats, whether
   * descriptions go, the confirmation that its code was looked at), for a
   * host that makes those itself: `<release_writes>/<name>` and below it,
   * with the same bodies as civex's own `/api/releases/<name>`. Left out,
   * civex's own. */
  release_writes?: string | null
}

declare global {
  interface Window {
    __CIVEX__?: Boot & Record<string, unknown>
    /** A host page that is not mounted may set this to the headers (its
     * sign-in) every request needs, for what `fetch` patching cannot reach. */
    __CIVEX_HEADERS__?: () => Record<string, string>
  }
}

/** What a host that mounts the app inside its own page (`embed.tsx`) tells it,
 * in place of `<base href>`, `window.__CIVEX__`, the global `fetch` and
 * `document.body`. Nothing is set when the app has the page to itself. One
 * mount at a time: the mount sets it, its unmount clears it. */
export interface MountedHost {
  base: string
  boot: Boot
  fetch?: typeof fetch
  /** Headers to add to requests `fetch` cannot carry (XHR uploads). */
  headers?: () => Record<string, string>
  /** Called with a release scope (the JSON of the API's `ReleaseScopeRequest`:
   * `records`, or `query`) when the person chooses "Release these…"; civex
   * has no release wizard of its own. */
  onRelease?: (scope: ReleaseScopeBody) => void
  /** Where floating UI (menus, popovers) is drawn: inside the mounted tree, so
   * it keeps the app's styles. */
  portal: HTMLElement
  /** The element holding the mounted app (its style scope). */
  root: HTMLElement
}

/** What a host is handed to release: the API's `ReleaseScopeRequest`. */
export interface ReleaseScopeBody {
  /** Exactly these records (by id). */
  records?: string[]
  /** Or every record this query lists (the API's `RecordQueryRequest`). */
  query?: object
}

let mounted: MountedHost | null = null

export function setMountedHost(host: MountedHost | null): void {
  mounted = host
}

/** Whether the app is mounted inside a host page (`embed.tsx`). */
export function isMounted(): boolean {
  return mounted !== null
}

/** The host's handler for "Release these…", if it has one: the item is shown
 * only then. */
export function hostRelease(): ((scope: ReleaseScopeBody) => void) | null {
  return mounted?.onRelease ?? null
}

/** `fetch` as the host wants the app's requests made (to add its sign-in), the
 * browser's own otherwise. Every request the app makes goes through this. */
export function hostFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
): Promise<Response> {
  return (mounted?.fetch ?? fetch)(input, init)
}

/** The host's request headers, for requests that cannot go through
 * `hostFetch` (an XHR upload, which reports progress). */
export function hostHeaders(): Record<string, string> {
  try {
    return (mounted ? mounted.headers?.() : window.__CIVEX_HEADERS__?.()) ?? {}
  } catch {
    return {}
  }
}

/** Opens an XHR carrying the host's headers (call after `xhr.open`). */
export function applyHostHeaders(xhr: XMLHttpRequest): void {
  for (const [k, v] of Object.entries(hostHeaders())) xhr.setRequestHeader(k, v)
}

/** Where a floating panel is drawn: `document.body`, or the mounted tree. */
export function portalRoot(): HTMLElement {
  return mounted?.portal ?? document.body
}

/** The element the app's custom properties (its tokens) are read from. */
export function styleRoot(): HTMLElement {
  return mounted?.root ?? document.documentElement
}

/** Adds a stylesheet a lazily loaded part of the app brings (a map's, a
 * terminal's): to the page, or, when mounted, inside the mounted tree so it
 * stays within it. Once per `id`. */
export function addStyles(id: string, css: string): void {
  const rootNode = mounted?.root.getRootNode()
  const into: ParentNode =
    rootNode instanceof ShadowRoot ? rootNode : document.head
  if (into.querySelector(`style[data-civex-style="${id}"]`)) return
  const style = document.createElement('style')
  style.dataset.civexStyle = id
  style.textContent = css
  into.append(style)
}

/** The focused element, looking inside the mounted tree's shadow root. */
export function focusedElement(): Element | null {
  const root = mounted?.root.getRootNode()
  return (root instanceof ShadowRoot ? root : document).activeElement
}

/** The path the app is served at, without a trailing slash: `''` at `/`,
 * `/p/acme/survey` under a host. Read from `<base href>`, which a host sets. */
export function basePath(doc: Document = document): string {
  if (mounted) return mounted.base.replace(/\/+$/, '')
  const href = doc.querySelector('base')?.getAttribute('href')
  if (!href) return ''
  try {
    return new URL(
      href,
      doc.location?.href ?? 'http://localhost/',
    ).pathname.replace(/\/+$/, '')
  } catch {
    return ''
  }
}

/** The address of an API path (`/records/1` → `/api/records/1`, under the
 * base path). Every request the app makes is built here or in `api/client`. */
export function apiUrl(path: string): string {
  return `${basePath()}/api${path}`
}

/** Where a change to release `name` is sent (`sub`: below it, as
 * `/code-review`): the host's `release_writes` when it gave one (a full
 * address), else civex's own API path. The one place this is decided. */
export function releaseWriteUrl(name: string, sub = ''): string {
  const path = `/${encodeURIComponent(name)}${sub}`
  const given = boot().release_writes
  if (!given) return `/releases${path}`
  const here =
    typeof window === 'undefined' ? 'http://localhost/' : window.location.href
  return new URL(given.replace(/\/+$/, '') + path, here).toString()
}

/** The boot object the page carried, or nothing. */
export function boot(): Boot {
  if (mounted) return mounted.boot
  const value = typeof window === 'undefined' ? undefined : window.__CIVEX__
  return value && typeof value === 'object' ? value : {}
}

/** A browser-storage key for this project: the key itself at `/`, so a
 * local civex keeps what it kept, and the key with the base path under a
 * host, so pins and recents of one project never show in another. */
export function projectKey(key: string): string {
  const base = basePath()
  return base ? `${key}@${base}` : key
}

/** Where to go once a session has ended: the host's sign-in page, told where
 * to come back to. None when the host has no such page (a local civex). */
export function loginRedirect(
  here: string = typeof window === 'undefined' ? '' : window.location.href,
): string | null {
  const login = boot().login_url
  if (!login) return null
  const url = new URL(login, here || 'http://localhost/')
  if (here) url.searchParams.set('next', here)
  return url.toString()
}

/** Whether the host draws the chrome (`boot().chrome === "embedded"`). */
export function isEmbedded(): boolean {
  return boot().chrome === 'embedded'
}

/** The name and logo the top bar shows: the host's, else civex's. */
export function brand(): { name: string; logo_url: string | null } {
  const given = boot().brand
  const name =
    typeof given?.name === 'string' && given.name.trim()
      ? given.name.trim()
      : 'civex'
  const logo =
    typeof given?.logo_url === 'string' && given.logo_url
      ? given.logo_url
      : null
  return { name, logo_url: logo }
}

/** Sets the boot `theme` tokens on `root`. Only custom properties (`--x`) with
 * string values are applied; anything else is ignored, so a theme can't set
 * arbitrary style. Returns the names it set. */
export function applyBootTheme(
  root: HTMLElement = document.documentElement,
  theme: Record<string, unknown> | undefined = boot().theme,
): string[] {
  if (!theme || typeof theme !== 'object') return []
  const set: string[] = []
  for (const [name, value] of Object.entries(theme)) {
    if (!name.startsWith('--') || typeof value !== 'string') continue
    root.style.setProperty(name, value)
    set.push(name)
  }
  return set
}
