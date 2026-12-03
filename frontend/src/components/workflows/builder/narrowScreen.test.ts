import { describe, expect, it } from 'vitest'

// The workflow editor on a phone (about 375px): nothing in it may widen the
// page. jsdom has no layout, so this checks the classes that decide it.
const sources = import.meta.glob(['./*.tsx', '../editor/*.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const code = Object.entries(sources).filter(
  ([file]) => !/\.test\.tsx?$/.test(file),
)

const classNames = (source: string) =>
  [...source.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)].map(
    (m) => m[1] ?? m[2],
  )

describe('the workflow editor on a narrow screen', () => {
  it('never keeps text on one line', () => {
    const offenders = code
      .filter(([, s]) => /\bwhitespace-nowrap\b/.test(s))
      .map(([f]) => f)
    expect(offenders).toEqual([])
  })

  it('cuts text short only inside a box that can shrink', () => {
    const offenders = code.flatMap(([file, s]) =>
      classNames(s)
        .filter((c) => /\btruncate\b/.test(c))
        .filter((c) => !/\b(min-w-0|max-w-[\w-]+|w-\d+)\b/.test(c))
        .map((c) => `${file}: ${c}`),
    )
    expect(offenders).toEqual([])
  })

  it('stacks the steps above the test pane on a narrow screen', () => {
    // SplitPane stacks its panes below lg and draws the draggable divider above.
    expect(sources['./WorkflowBuilder.tsx']).toMatch(/<SplitPane\b/)
  })
})
