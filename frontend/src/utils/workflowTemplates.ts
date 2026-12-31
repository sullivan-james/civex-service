/**
 * The workflows "New workflow" offers to start from. Each is ordinary YAML
 * that the builder then shows: a starting point, not a separate kind of
 * workflow, so anything made from one can be changed in every way. Settings
 * the person must choose are left blank (the builder marks them), and every
 * template starts switched off, so its first run is one someone chose after
 * trying it.
 */

export interface WorkflowTemplate {
  id: string
  title: string
  description: string
  /** The YAML, for a workflow on records of `schema` ('' when not chosen). */
  build: (schema: string) => string
}

const head = (name: string) =>
  `format: 2\nname: ${JSON.stringify(name)}\nenabled: false\n`

const onChange = (schema: string) =>
  schema
    ? `triggers:\n  record_updated:\n    schema: ${JSON.stringify(schema)}\n`
    : ''

const ASKS_FILES = 'inputs:\n  files:\n    type: files\n    label: Files\n'

export const WORKFLOW_TEMPLATES: WorkflowTemplate[] = [
  {
    id: 'blank',
    title: 'Start from nothing',
    description: 'Choose when it runs and add the steps yourself.',
    build: (schema) => `${head('New workflow')}${onChange(schema)}steps: []\n`,
  },
  {
    id: 'from-file-name',
    title: 'Fill a field from a file’s name',
    description:
      'When a file is added, take a date, number or code out of its name and put it in a field.',
    build: (
      schema,
    ) => `${head('Fill a field from the file name')}${onChange(schema)}steps:
  - id: read
    uses: civex/records
  - id: take_from_name
    uses: civex/value_from_filename
    gets: [files]
  - id: set_field
    uses: civex/save
    gets: [value]
`,
  },
  {
    id: 'script',
    title: 'Run a script on each record',
    description:
      'When a record changes, give its fields and files to a script and save what it works out.',
    build: (schema) => `${head('Run a script')}environment:
  image: python:3.12-slim
${onChange(schema)}steps:
  - id: read
    uses: civex/records
  - id: work_out
    run: ""
    gets: [records, files]
    gives: {results: table}
  - id: save
    uses: civex/save
    gets: {rows: results}
`,
  },
  {
    id: 'match-files',
    title: 'Put files on matching records',
    description:
      'Run it with a batch of files; each goes on the record whose number or code is in its name.',
    build: () => `${head('Put files on matching records')}${ASKS_FILES}steps:
  - id: match
    uses: civex/save
    gets: [files]
`,
  },
  {
    id: 'record-per-file',
    title: 'Make a record for each file',
    description: 'Run it with a batch of files; each becomes a new record.',
    build: () => `${head('Make a record for each file')}${ASKS_FILES}steps:
  - id: make_records
    uses: civex/save
    config:
      if_exists: add_new
    gets: [files]
`,
  },
  {
    id: 'table',
    title: 'Add or update records from a table',
    description:
      'When a CSV, TSV or Excel file is added, make or update a record for each row.',
    build: (schema) => `${head('Records from a table')}${onChange(schema)}steps:
  - id: read
    uses: civex/records
  - id: read_table
    uses: civex/table
    gets: [files]
  - id: save
    uses: civex/save
    gets: {rows: table}
`,
  },
]
