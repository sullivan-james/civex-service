import type { PortKind } from './workflowModel'

/** Working code to start a command from: it reads each thing the step gets
 * from `in/` and writes each thing it gives to `out/`, with nothing beyond
 * the language's own library (so it runs in a slim image). */

export interface StarterIo {
  gets: { name: string; kind: PortKind }[]
  gives: { name: string; kind: PortKind }[]
}

/** Where a port is, from the folder a step runs in: `in/means.csv`, `in/plots`,
 * `in/count.txt`. */
export const portPath = (
  side: 'in' | 'out',
  { name, kind }: { name: string; kind: PortKind },
) =>
  `${side}/${name}${kind === 'table' ? '.csv' : kind === 'value' ? '.txt' : ''}`

/** A name as a variable: `begin-time` -> `begin_time`. */
const ident = (name: string) => name.replace(/[^A-Za-z0-9_]+/g, '_')

type Port = StarterIo['gets'][number]

interface Language {
  comment: string
  /** The lines before anything else. */
  head: (io: StarterIo) => string[]
  read: Record<PortKind, (v: string, path: string) => string[]>
  /** `rows`: the first table read, to give back until there is real code. */
  write: Record<PortKind, (path: string, rows: string | null) => string[]>
}

const LANGUAGES: Record<string, Language> = {
  python: {
    comment: '#',
    head: ({ gets, gives }) => [
      ...([...gets, ...gives].some((p) => p.kind === 'table')
        ? ['import csv']
        : []),
      'from pathlib import Path',
    ],
    read: {
      table: (v, path) => [
        `with open("${path}", newline="", encoding="utf-8") as f:`,
        `    ${v} = list(csv.DictReader(f))  # rows, each a dict by column`,
      ],
      files: (v, path) => [
        `${v} = sorted(p for p in Path("${path}").rglob("*") if p.is_file())`,
      ],
      value: (v, path) => [
        `${v} = Path("${path}").read_text(encoding="utf-8").strip()`,
      ],
    },
    write: {
      table: (path, rows) => [
        ...(rows ? [] : ['rows = []  # dicts, one per row']),
        `with open("${path}", "w", newline="", encoding="utf-8") as f:`,
        `    w = csv.DictWriter(f, fieldnames=list(${rows ?? 'rows'}[0]) if ${rows ?? 'rows'} else [])`,
        '    w.writeheader()',
        `    w.writerows(${rows ?? 'rows'})`,
      ],
      files: (path) => [
        `Path("${path}").mkdir(parents=True, exist_ok=True)  # write each file in it`,
      ],
      value: (path) => [
        `Path("${path}").write_text(str(""), encoding="utf-8")  # the value`,
      ],
    },
  },
  shell: {
    comment: '#',
    head: () => ['set -eu'],
    read: {
      table: (v, path) => [`${v}="${path}"`],
      files: (v, path) => [`${v}_dir="${path}"`],
      value: (v, path) => [`${v}=$(cat "${path}")`],
    },
    write: {
      table: (path) => [`# write a CSV with a header row to ${path}`],
      files: (path) => [`mkdir -p "${path}"`],
      value: (path) => [`echo "" > "${path}"`],
    },
  },
  r: {
    comment: '#',
    head: () => [],
    read: {
      table: (v, path) => [`${v} <- read.csv("${path}", check.names = FALSE)`],
      files: (v, path) => [
        `${v} <- list.files("${path}", full.names = TRUE, recursive = TRUE)`,
      ],
      value: (v, path) => [`${v} <- readLines("${path}")`],
    },
    write: {
      table: (path, rows) => [
        `write.csv(${rows ?? 'data.frame()'}, "${path}", row.names = FALSE, na = "")`,
      ],
      files: (path) => [
        `dir.create("${path}", showWarnings = FALSE, recursive = TRUE)`,
      ],
      value: (path) => [`writeLines("", "${path}")`],
    },
  },
}

/** The starter for a language (`python`, `r`, `shell`); null for one there is
 * none for. */
export function starterCode(language: string, io: StarterIo): string | null {
  const l = LANGUAGES[language]
  if (!l) return null
  const table = io.gets.find((g) => g.kind === 'table')
  const part = (said: string, p: Port, lines: string[]) => [
    '',
    `${l.comment} ${said} ${p.name} (${p.kind})`,
    ...lines,
  ]
  return (
    [
      ...l.head(io),
      ...io.gets.flatMap((g) =>
        part('gets', g, l.read[g.kind](ident(g.name), portPath('in', g))),
      ),
      '',
      `${l.comment} Your code here.`,
      ...io.gives.flatMap((g) =>
        part(
          'gives',
          g,
          l.write[g.kind](portPath('out', g), table ? ident(table.name) : null),
        ),
      ),
    ]
      .join('\n')
      .trimStart() + '\n'
  )
}
