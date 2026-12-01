import { createContext, useContext, useState, type ReactNode } from 'react'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
import { useRecord } from '../../hooks/useRecords'
import { Button } from '../ui'

interface Value {
  /** The record every Run this step and Try uses; null: the one changed last. */
  id: string | null
  set: (id: string | null) => void
}

const Ctx = createContext<Value>({ id: null, set: () => {} })

/** The one sample the editor tests with, chosen once. */
export const useSample = () => useContext(Ctx)

export function SampleProvider({ children }: { children: ReactNode }) {
  const [id, set] = useState<string | null>(null)
  return <Ctx.Provider value={{ id, set }}>{children}</Ctx.Provider>
}

/** "Testing with: *Recording 12* · Change", on every page of the editor. */
export function SampleBar({ schema, kind }: { schema: string; kind: string }) {
  const { id, set } = useSample()
  const { data } = useRecord(id)
  const [choosing, setChoosing] = useState(false)
  if (!schema) return null
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-fg-muted">Testing with</span>
      <b className="font-semibold">
        {id ? (data?.natural_name ?? '…') : `the latest ${kind}`}
      </b>
      <Button size="sm" variant="ghost" onClick={() => setChoosing((c) => !c)}>
        Change
      </Button>
      {choosing && (
        <div className="min-w-64">
          <RecordSearchPicker
            schemaName={schema}
            value={id ?? undefined}
            onChange={(next) => {
              set(next ?? null)
              if (next) setChoosing(false)
            }}
            aria-label="Sample record"
            placeholder={`Search ${kind} records`}
          />
        </div>
      )}
    </div>
  )
}
