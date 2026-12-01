import { describe, expect, it } from 'vitest'
import { starterCode } from './starterCode'

const io = {
  gets: [
    { name: 'table', kind: 'table' as const, from: 'Read table' },
    { name: 'selection_table_file', kind: 'files' as const },
    { name: 'threshold', kind: 'value' as const },
  ],
  gives: [
    { name: 'table', kind: 'table' as const },
    { name: 'label', kind: 'value' as const },
  ],
}

describe('starter code for a commands step', () => {
  it('reads each input and writes each result by name, in plain Python', () => {
    const code = starterCode('python', io) as string
    expect(code).toContain('# table: table (from Read table)')
    expect(code).toContain('with open(f"{IN}/table.csv", newline="") as f:')
    expect(code).toContain('table = list(csv.DictReader(f))')
    expect(code).toContain('os.listdir(f"{IN}/selection_table_file")')
    expect(code).toContain('threshold = open(f"{IN}/threshold").read().strip()')
    expect(code).toContain(
      'with open(f"{OUT}/table.csv", "w", newline="") as f:',
    )
    expect(code).toContain('with open(f"{OUT}/label", "w") as f:')
    // nothing beyond the standard library
    expect(code.match(/^import .*/gm)).toEqual(['import csv', 'import os'])
  })

  it('follows what the step gets: no table, no csv', () => {
    const code = starterCode('python', {
      gets: [{ name: 'n', kind: 'value' }],
      gives: [],
    }) as string
    expect(code).not.toContain('import csv')
    expect(code).toContain('n = open(f"{IN}/n").read().strip()')
  })

  it('has shell, R and Node too, and none for a language it does not know', () => {
    expect(starterCode('shell', io)).toContain('table="$CIVEX_IN/table.csv"')
    expect(starterCode('r', io)).toContain(
      'table <- read.csv(file.path(IN, "table.csv"), check.names = FALSE)',
    )
    expect(starterCode('node', io)).toContain("path.join(IN, 'table.csv')")
    expect(starterCode('java', io)).toBeNull()
  })
})
