import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { workflowsApi, type WorkflowRules as Rules } from '../../api/workflows'
import { useHasFeature } from '../../hooks/useFeatures'
import { Chip, Problem } from '../ui'

/** The host's rules for a workflow (who may run it, whose runs wait for
 * approval): neither rules nor error where the host keeps none. `error` is
 * only a failure to read them, which is worth saying. */
export function useWorkflowRules(stem: string): {
  rules?: Rules
  error: Error | null
} {
  const has = useHasFeature()
  const { data, error } = useQuery({
    queryKey: ['workflows', stem, 'rules'],
    queryFn: () => workflowsApi.rules(stem),
    enabled: has('hosted_runs'),
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  })
  const none = error instanceof ApiError && error.status < 500
  return { rules: data, error: none ? null : error }
}

/** Each rule as a list of the groups it can name, ticked when chosen. */
export function WorkflowRules({ stem, rules }: { stem: string; rules: Rules }) {
  const qc = useQueryClient()
  const save = useMutation({
    mutationFn: (chosen: Record<string, string[]>) =>
      workflowsApi.setRules(stem, chosen),
    onSuccess: (next) => qc.setQueryData(['workflows', stem, 'rules'], next),
  })
  const toggle = (key: string, chosen: string[], id: string, on: boolean) =>
    save.mutate({
      [key]: on ? [...chosen, id] : chosen.filter((c) => c !== id),
    })
  return (
    <div className="flex flex-col gap-5">
      {rules.rules.map((rule) => (
        <section key={rule.key} aria-label={rule.label} className="space-y-2">
          <h3 className="text-sm font-semibold text-fg">{rule.label}</h3>
          {rule.chosen.length === 0 && (
            <p className="text-sm text-fg-muted">{rule.help}</p>
          )}
          {rules.choices.length > 0 && (
            <div
              role="group"
              aria-label={rule.label}
              className="flex flex-wrap gap-2"
            >
              {rules.choices.map((c) => (
                <Chip
                  key={c.id}
                  selected={rule.chosen.includes(c.id)}
                  disabled={!rules.can_edit || save.isPending}
                  onClick={() =>
                    toggle(
                      rule.key,
                      rule.chosen,
                      c.id,
                      !rule.chosen.includes(c.id),
                    )
                  }
                >
                  {c.count == null ? c.name : `${c.name} (${c.count})`}
                </Chip>
              ))}
            </div>
          )}
        </section>
      ))}
      <Problem of={save.error} />
      {rules.manage_url && (
        <a
          href={rules.manage_url}
          className="text-sm text-accent hover:underline"
        >
          Change who is in each
        </a>
      )}
    </div>
  )
}
