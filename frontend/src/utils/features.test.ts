import { describe, expect, it } from 'vitest'
import { localFeatures, offered } from './features'

describe('offered', () => {
  it('applies to everything a local civex does until the server says less', () => {
    expect(offered(localFeatures, { feature: 'volumes' })).toBe(true)
    expect(offered(localFeatures, { feature: 'terminal' })).toBe(true)
  })

  it('hides what a narrower server does not do', () => {
    const hosted = new Set(['ai'])
    expect(offered(hosted, { feature: 'volumes' })).toBe(false)
    expect(offered(hosted, { feature: 'ai' })).toBe(true)
  })

  it('always applies to an item that names no feature', () => {
    expect(offered(new Set(), {})).toBe(true)
  })

  it('counts every settings section as off when the settings umbrella is', () => {
    const noUmbrella = new Set(['settings_map', 'settings_devices', 'terminal'])
    expect(offered(noUmbrella, { feature: 'settings_map' })).toBe(false)
    expect(
      offered(noUmbrella, { feature: ['accounts', 'settings_members'] }),
    ).toBe(false)
    expect(offered(noUmbrella, { feature: 'terminal' })).toBe(true)
    const withUmbrella = new Set(['settings', 'settings_map'])
    expect(offered(withUmbrella, { feature: 'settings_map' })).toBe(true)
    expect(offered(withUmbrella, { feature: 'settings_retention' })).toBe(false)
  })
})

describe('workflows kept in the library', () => {
  it('shows workflows on a machine or a host, and says which', async () => {
    const { featureOn, workflowsInLibrary } = await import('./features')
    const machine = new Set(['local_workflows'])
    const host = new Set(['workflow_library'])
    expect(
      featureOn(machine, 'workflows') && featureOn(host, 'workflows'),
    ).toBe(true)
    expect(featureOn(new Set(['accounts']), 'workflows')).toBe(false)
    expect(workflowsInLibrary(host)).toBe(true)
    expect(workflowsInLibrary(machine)).toBe(false)
    expect(
      workflowsInLibrary(new Set(['workflow_library', 'local_workflows'])),
    ).toBe(false)
  })
})
