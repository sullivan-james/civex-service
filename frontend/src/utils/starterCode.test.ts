import { describe, expect, it } from 'vitest'
import { starterCode, type StarterIo } from './starterCode'

const io: StarterIo = {
  gets: [
    { name: 'calls', kind: 'table' },
    { name: 'audio', kind: 'files' },
    { name: 'cut-off', kind: 'value' },
  ],
  gives: [
    { name: 'means', kind: 'table' },
    { name: 'label', kind: 'value' },
  ],
}

describe('starter code for a command', () => {
  it('reads each port from in/ and writes each to out/, in plain Python', () => {
    const code = starterCode('python', io) as string
    expect(code).toContain('with open("in/calls.csv", newline="", encoding')
    expect(code).toContain('calls = list(csv.DictReader(f))')
    expect(code).toContain('Path("in/audio").rglob("*")')
    expect(code).toContain('cut_off = Path("in/cut-off.txt").read_text(')
    expect(code).toContain('with open("out/means.csv", "w"')
    expect(code).toContain('w.writerows(calls)')
    expect(code).toContain('Path("out/label.txt").write_text(')
    // nothing beyond the standard library
    expect(code.match(/^(import|from) .*/gm)).toEqual([
      'import csv',
      'from pathlib import Path',
    ])
  })

  it('follows what the step gets: no table, no csv', () => {
    const code = starterCode('python', { gets: [io.gets[2]], gives: [] })
    expect(code).not.toContain('import csv')
  })

  it('has shell and R too, and none for a language it does not know', () => {
    expect(starterCode('shell', io)).toContain('calls="in/calls.csv"')
    expect(starterCode('r', io)).toContain(
      'calls <- read.csv("in/calls.csv", check.names = FALSE)',
    )
    expect(starterCode('java', io)).toBeNull()
  })
})
