import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { errorMessage } from '../../lib/errors'
import { settingsApi } from '../../api/settings'
import { setMapSettings } from '../../hooks/useMapSettings'
import { Button, ErrorState, Skeleton, TextField, Problem } from '../ui'

const KEY = ['settings', 'map']

const SAMPLE = 'https://tile.example.org/{z}/{x}/{y}.png'

function MapForm({ url, credit }: { url: string; credit: string }) {
  const qc = useQueryClient()
  const [tileUrl, setTileUrl] = useState(url)
  const [attribution, setAttribution] = useState(credit)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const dirty = tileUrl !== url || attribution !== credit

  async function save() {
    setSaving(true)
    setError(null)
    try {
      const saved = await settingsApi.updateMap({
        tile_url: tileUrl.trim() || null,
        attribution: attribution.trim() || null,
      })
      setMapSettings(saved)
      qc.setQueryData(KEY, saved)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="max-w-xl space-y-3">
      <TextField
        label="Map tile URL"
        info={`An XYZ tile server with {z}, {x} and {y}, for example ${SAMPLE}. Leave empty to use only the built-in coastlines.`}
        value={tileUrl}
        onValue={setTileUrl}
        placeholder="Built-in coastlines only"
        inputMode="url"
        autoCapitalize="none"
        spellCheck={false}
        className="font-mono"
      />
      {tileUrl.trim() && (
        <TextField
          label="Credit shown on the map"
          info="Plain text, as the tile provider asks for it."
          value={attribution}
          onValue={setAttribution}
          placeholder="© OpenStreetMap contributors"
        />
      )}
      <Problem of={error} className="text-xs" />
      <Button size="sm" disabled={!dirty || saving} onClick={() => void save()}>
        {saving ? 'Saving…' : 'Save'}
      </Button>
    </div>
  )
}

export default function MapSection() {
  // Read here rather than from `useMapSettings`, which can't say that it failed.
  const { data: settings, error } = useQuery({
    queryKey: KEY,
    queryFn: settingsApi.getMap,
    refetchOnWindowFocus: false,
  })
  return (
    <div>
      {error && !settings ? (
        <ErrorState message={errorMessage(error)} />
      ) : !settings ? (
        <Skeleton className="h-9 w-80" />
      ) : (
        <MapForm
          key={`${settings.tile_url}|${settings.attribution}`}
          url={settings.tile_url ?? ''}
          credit={settings.attribution ?? ''}
        />
      )}
    </div>
  )
}
