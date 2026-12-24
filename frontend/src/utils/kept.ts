/** Small choices kept in this browser, as text by key. Where storage is
 * blocked or full nothing is kept: a choice then lasts for this page. */
type Where = 'localStorage' | 'sessionStorage'

const CHANGED = 'civex:kept'

export function kept(
  key: string,
  where: Where = 'localStorage',
): string | null {
  try {
    return window[where].getItem(key)
  } catch {
    return null
  }
}

/** The same, read as JSON; `fallback` when there is none, or it isn't. */
export function keptJson<T>(key: string, fallback: T, where?: Where): T {
  try {
    const raw = kept(key, where)
    return raw === null ? fallback : (JSON.parse(raw) as T)
  } catch {
    return fallback
  }
}

/** Keep `value`, or nothing (null), and tell whoever is following. */
export function keep(key: string, value: string | null, where?: Where): void {
  try {
    const storage = window[where ?? 'localStorage']
    if (value === null) storage.removeItem(key)
    else storage.setItem(key, value)
  } catch {
    // Not kept.
  }
  window.dispatchEvent(new Event(CHANGED))
}

/** Told when anything kept changes, here or in another tab. */
export function onKept(listener: () => void): () => void {
  window.addEventListener(CHANGED, listener)
  window.addEventListener('storage', listener)
  return () => {
    window.removeEventListener(CHANGED, listener)
    window.removeEventListener('storage', listener)
  }
}
