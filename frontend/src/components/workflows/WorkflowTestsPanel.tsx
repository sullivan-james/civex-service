import { useState } from 'react'
import CodeMirror from '@uiw/react-codemirror'
import { yaml } from '@codemirror/lang-yaml'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { workflowsApi, type TestCaseResult } from '../../api/workflows'
import { ApiError } from '../../api/client'
import { Button, Card } from '../ui'

const EXAMPLE = `- name: trims the title
  fields: {title: "  hello "}
  expect: {title: hello}
`

/** Saved test cases for a saved workflow: a record with these fields is made,
 * the workflow tried on it, and the result checked. Nothing is kept. */
export function WorkflowTestsPanel({ stem }: { stem: string }) {
  const qc = useQueryClient()
  const saved = useQuery({
    queryKey: ['workflows', stem, 'tests'],
    queryFn: () => workflowsApi.tests(stem),
  })
  const [edited, setEdited] = useState<string | null>(null)
  const text = edited ?? saved.data?.content ?? ''
  const [results, setResults] = useState<TestCaseResult[] | null>(null)

  const save = useMutation({
    mutationFn: () => workflowsApi.saveTests(stem, text),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workflows', stem, 'tests'] }),
  })
  const run = useMutation({
    mutationFn: async () => {
      await workflowsApi.saveTests(stem, text)
      return workflowsApi.runTests(stem)
    },
    onSuccess: setResults,
  })
  const error = [save.error, run.error].find((e) => e instanceof ApiError)

  return (
    <Card>
      <div className="flex flex-col gap-2 p-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium">Test cases</h3>
          <div className="flex gap-2">
            <Button
              variant="default"
              onClick={() => save.mutate()}
              disabled={save.isPending}
            >
              Save
            </Button>
            <Button
              variant="primary"
              onClick={() => run.mutate()}
              disabled={run.isPending}
            >
              Run tests
            </Button>
          </div>
        </div>
        <CodeMirror
          value={text}
          height="140px"
          extensions={[yaml()]}
          placeholder={EXAMPLE}
          onChange={setEdited}
          aria-label="Test cases"
        />
        {error && (
          <p role="alert" className="text-sm text-danger">
            {(error as ApiError).message}
          </p>
        )}
        {results?.length === 0 && (
          <p className="text-sm">There are no test cases yet.</p>
        )}
        <ul className="flex flex-col gap-1 text-sm">
          {results?.map((r) => (
            <li key={r.name}>
              {r.ok ? 'Passed' : 'Failed'}: {r.name}
              {r.problems.map((p) => (
                <div key={p} className="ml-4 text-danger">
                  {p}
                </div>
              ))}
            </li>
          ))}
        </ul>
      </div>
    </Card>
  )
}
