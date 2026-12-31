import { Button } from '../ui'
import { useState } from 'react'
import { Check } from '../ui/icons'

export default function CodeBlock({
  lang,
  code,
}: {
  lang: string
  code: string
}) {
  const [copied, setCopied] = useState<'yes' | 'no' | null>(null)
  // The clipboard is not there on a page served without https, and may refuse.
  async function copy() {
    let done: 'yes' | 'no' = 'no'
    try {
      await navigator.clipboard.writeText(code)
      done = 'yes'
    } catch {
      // Said below.
    }
    setCopied(done)
    setTimeout(() => setCopied(null), 1500)
  }
  return (
    <div className="relative my-2 rounded-md border border-border bg-canvas-subtle text-xs font-mono overflow-x-auto">
      <div className="flex items-center justify-between px-3 py-1 border-b border-border bg-border-muted">
        <span className="text-fg-muted">{lang}</span>
        <Button size="sm" variant="ghost" onClick={copy}>
          {copied === 'yes' ? (
            <>
              <Check size={12} /> Copied
            </>
          ) : copied === 'no' ? (
            'Could not copy'
          ) : (
            'Copy'
          )}
        </Button>
      </div>
      <pre className="p-3 whitespace-pre-wrap break-words">{code}</pre>
    </div>
  )
}
