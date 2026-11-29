import { api } from './client'
import type { IOSpec, StepInfo } from './steps'

export type { ConfigProperty } from './steps'
export { configType } from './steps'
export type PluginIOSpec = IOSpec

export interface PluginInfo extends StepInfo {
  builtin: boolean
  filename: string | null
}

export interface PluginSource {
  filename: string
  code: string
}

export interface PluginLoadError {
  filename: string
  error: string
}

export const pluginsApi = {
  list: () => api.get<PluginInfo[]>('/plugins'),
  loadErrors: () => api.get<PluginLoadError[]>('/plugins/errors'),
  source: (filename: string) =>
    api.get<PluginSource>(`/plugins/${encodeURIComponent(filename)}/source`),
  save: (name: string, code: string) =>
    api.post<{ filename: string }>('/plugins', { name, code }),
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.upload<{ filename: string; plugin_id: string }>(
      '/plugins/upload',
      form,
    )
  },
  delete: (filename: string, force = false) =>
    api.delete<void>(
      `/plugins/${encodeURIComponent(filename)}${force ? '?force=true' : ''}`,
    ),
}
