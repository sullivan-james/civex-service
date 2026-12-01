import { useMutation, useQueryClient } from '@tanstack/react-query'
import { workflowsApi } from '../../api/workflows'
import { Button } from '../ui'

/** A workflow the host has stopped starting by itself (after repeated
 * failures): why, and the way to let it start again. */
export function StoppedNotice({
  stem,
  reason,
}: {
  stem: string
  reason: string
}) {
  const qc = useQueryClient()
  const again = useMutation({
    mutationFn: () => workflowsApi.startAgain(stem),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['workflows'] }),
  })
  return (
    <span className="flex flex-wrap items-center gap-2 text-xs text-attention">
      <span>{reason}</span>
      <Button
        size="sm"
        disabled={again.isPending}
        onClick={(e) => {
          e.stopPropagation()
          again.mutate()
        }}
      >
        Start again
      </Button>
      {again.error && (
        <span role="alert" className="text-danger">
          {again.error.message}
        </span>
      )}
    </span>
  )
}
