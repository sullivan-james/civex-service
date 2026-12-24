import { useQuery } from '@tanstack/react-query'
import {
  exportDefinitionsApi,
  type CreateExportDefinition,
  type UpdateExportDefinition,
} from '../api/exportDefinitions'
import { useAction } from './useAction'

const DEFINITIONS = ['export-definitions']
const AVAILABLE = ['file-access', 'definitions']

/** The exports saved with one schema. */
export function useExportDefinitions(schema: string | undefined) {
  return useQuery({
    queryKey: [...DEFINITIONS, schema],
    queryFn: () => exportDefinitionsApi.list(schema!),
    enabled: !!schema,
  })
}

/** The exports to offer on a record of a schema, or on a collection. */
export function useAvailableExports(
  where: { schema: string } | { collection: string } | null,
) {
  return useQuery({
    queryKey: [...AVAILABLE, where],
    queryFn: () => exportDefinitionsApi.available(where!),
    enabled: where !== null,
  })
}

/** Every saved export, whatever schema it is saved with. */
export function useAllExports() {
  return useQuery({
    queryKey: [...AVAILABLE, 'all'],
    queryFn: exportDefinitionsApi.all,
  })
}

/** Create an export on a schema, or change one (`name` given). */
export const useSaveExportDefinition = (schema: string) =>
  useAction(
    ({
      name,
      body,
    }: {
      /** The existing export to change; absent to create. */
      name?: string
      body: CreateExportDefinition | UpdateExportDefinition
    }) =>
      name
        ? exportDefinitionsApi.update(
            schema,
            name,
            body as UpdateExportDefinition,
          )
        : exportDefinitionsApi.create(schema, body as CreateExportDefinition),
    { stale: [DEFINITIONS, AVAILABLE] },
  )

/** Delete an export, from the schema it is saved with (which may be one above
 * the schema whose tab it is shown on). */
export const useDeleteExportDefinition = () =>
  useAction(
    (v: { schema: string; name: string }) =>
      exportDefinitionsApi.delete(v.schema, v.name),
    { stale: [DEFINITIONS, AVAILABLE] },
  )
