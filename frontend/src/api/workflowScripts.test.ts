import { afterEach, expect, it, vi } from 'vitest'
import { json, onFetch } from '../test/server'
import { workflowsApi } from './workflows'

afterEach(() => vi.unstubAllGlobals())

it('saves a script against the version last read or saved', async () => {
  const sent: unknown[] = []
  let version = 3
  onFetch((_url, init) => {
    if (init?.method === 'PUT') {
      sent.push(JSON.parse(String(init.body)).base_version)
      version += 1
    }
    return json({ path: 'steps/w/a.py', content: '', version })
  })
  // Never read: nothing is known of what is there.
  await workflowsApi.saveScript('steps/w/new.py', 'x')
  await workflowsApi.getScript('steps/w/a.py')
  await workflowsApi.saveScript('steps/w/a.py', 'x')
  await workflowsApi.saveScript('steps/w/a.py', 'y')
  expect(sent).toEqual([undefined, 4, 5])
})
