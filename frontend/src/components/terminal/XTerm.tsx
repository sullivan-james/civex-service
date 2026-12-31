import { useEffect, useId, useRef, useState } from 'react'
import { Terminal, type ITheme } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import xtermCss from '@xterm/xterm/css/xterm.css?inline'
import { useTheme } from '../../hooks/useTheme'
import { Button } from '../ui'
import { addStyles, apiUrl, styleRoot } from '../../utils/host'

// xterm renders to canvas, which can't resolve CSS custom properties, so
// the current token values are read out of computed styles instead.
function xtermTheme(): ITheme {
  const style = getComputedStyle(styleRoot())
  const token = (name: string) => style.getPropertyValue(name).trim()
  return {
    background: token('--color-canvas'),
    foreground: token('--color-fg'),
    cursor: token('--color-accent'),
    cursorAccent: token('--color-canvas'),
    selectionBackground: token('--color-accent-muted'),
    black: token('--color-canvas'),
    brightBlack: token('--color-fg-subtle'),
    red: token('--color-danger'),
    brightRed: token('--color-danger-emphasis'),
    green: token('--color-success'),
    brightGreen: token('--color-success-emphasis'),
    yellow: token('--color-attention'),
    brightYellow: token('--color-attention-emphasis'),
    blue: token('--color-accent'),
    brightBlue: token('--color-accent-emphasis'),
    magenta: token('--color-accent-emphasis'),
    brightMagenta: token('--color-accent-emphasis'),
    cyan: token('--color-success-emphasis'),
    brightCyan: token('--color-success-emphasis'),
    white: token('--color-fg-muted'),
    brightWhite: token('--color-fg'),
  }
}

/** A terminal over a websocket to `path`: keystrokes go as binary, resizes as
 * JSON. `hello`, when given, is sent first as JSON (what to open). When the
 * connection is lost what was printed stays, and it can be connected again (to
 * a new shell). Tab goes to the shell, so the way out by keyboard is Escape,
 * then Tab, as in the code editors. */
export function XTerm({
  path,
  hello,
  height = 'calc(100dvh - 220px)',
}: {
  path: string
  hello?: unknown
  height?: string
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const { resolved: theme } = useTheme()
  const termRef = useRef<Terminal | null>(null)
  const hint = useId()
  const [link, setLink] = useState<'connecting' | 'open' | 'closed'>(
    'connecting',
  )
  const [attempt, setAttempt] = useState(0)
  // Opened once: what it was opened with is what it runs.
  const first = useRef(hello)

  useEffect(() => {
    addStyles('xterm', xtermCss)
    const box = containerRef.current!
    const term = new Terminal({
      cursorBlink: true,
      fontSize: 13,
      fontFamily: 'monospace',
      theme: xtermTheme(),
    })
    termRef.current = term
    const fitAddon = new FitAddon()
    term.loadAddon(fitAddon)
    term.open(box)
    term.textarea?.setAttribute('aria-describedby', hint)

    // Escape still goes to the shell; a Tab right after it is the browser's.
    let escaped = false
    term.attachCustomKeyEventHandler((e) => {
      if (e.type !== 'keydown' || e.key === 'Shift') return true
      const leave = escaped && e.key === 'Tab'
      escaped = e.key === 'Escape'
      return !leave
    })

    // The box changes size with the window, a side panel or a phone turned.
    // Not while it is hidden: the shell would be told it has no columns.
    const fit = () => {
      if (box.clientWidth > 0 && box.clientHeight > 0) fitAddon.fit()
    }
    fit()
    const resize = new ResizeObserver(fit)
    resize.observe(box)

    return () => {
      resize.disconnect()
      term.dispose()
      termRef.current = null
    }
  }, [path, hint])

  useEffect(() => {
    const term = termRef.current
    if (!term) return
    let current = true
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(
      `${protocol}//${window.location.host}${apiUrl(path)}`,
    )
    ws.binaryType = 'arraybuffer'

    ws.onmessage = (e) => {
      if (!current) return
      if (e.data instanceof ArrayBuffer) {
        term.write(new Uint8Array(e.data))
      } else {
        term.write(e.data as string)
      }
    }

    const sendResize = () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(
          JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }),
        )
      }
    }

    ws.onopen = () => {
      if (!current) return
      if (first.current !== undefined) ws.send(JSON.stringify(first.current))
      sendResize()
      setLink('open')
    }
    ws.onclose = () => {
      if (!current) return
      term.write('\r\n\x1b[31m[disconnected]\x1b[0m\r\n')
      setLink('closed')
    }

    // Sent as binary so the backend can tell raw keystrokes apart from JSON resize control messages.
    const typed = term.onData((data) => {
      if (ws.readyState === WebSocket.OPEN)
        ws.send(new TextEncoder().encode(data))
    })
    const resized = term.onResize(sendResize)

    return () => {
      current = false
      typed.dispose()
      resized.dispose()
      ws.close()
    }
  }, [path, attempt])

  useEffect(() => {
    if (termRef.current) termRef.current.options.theme = xtermTheme()
  }, [theme])

  return (
    <div className="group space-y-2">
      <div
        ref={containerRef}
        className="rounded-lg border border-border overflow-hidden"
        style={{ height, minHeight: '12rem' }}
      />
      <div className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
        <span role="status">
          {link === 'connecting'
            ? 'Connecting…'
            : link === 'closed'
              ? 'Disconnected.'
              : ''}
        </span>
        {link === 'closed' && (
          <Button
            size="sm"
            onClick={() => {
              setLink('connecting')
              setAttempt((n) => n + 1)
              termRef.current?.focus()
            }}
          >
            Connect again
          </Button>
        )}
        {/* Shown to whoever is in it, and read out with its name. */}
        <span
          id={hint}
          className="sr-only group-focus-within:not-sr-only text-xs"
        >
          Press Escape, then Tab, to leave the terminal.
        </span>
      </div>
    </div>
  )
}
