import { useHostedFiles } from '../../../hooks/useFeatures'
import { useVolumes } from '../../../hooks/useStore'
import { StatTile } from '../StatTile'
import { formatBytes } from '../format'
import { WidgetCard } from '../WidgetCard'

/** Storage usage per volume, from `VolumeStatsResponse` -- a snapshot, not
 * governed by the shared date-range/dataset/schema filter bar since volume
 * usage isn't scoped to any of those dimensions. Full volume management
 * (add/edit/remove, write-queue order) lives in Settings > Storage; this widget only
 * summarizes. */
export function StorageUsageWidget() {
  // A host keeps the files: there are no drives to summarise.
  const hosted = useHostedFiles()
  return hosted ? null : <DriveUsage />
}

function DriveUsage() {
  const query = useVolumes()
  const volumes = query.data

  return (
    <WidgetCard
      title="Storage usage"
      description="Used space by drive"
      viewRunsTo="/settings/storage"
      viewRunsLabel="Manage drives"
      query={query}
      loadingHeight="h-[80px]"
      empty={
        (!volumes || volumes.length === 0) && {
          title: 'No drives configured',
          message: 'Add a storage drive in Settings to see usage here.',
        }
      }
    >
      {volumes && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {volumes.map((vol) => (
            <StatTile
              key={vol.name}
              label={vol.warning ? `${vol.name} (low space)` : vol.name}
              value={
                vol.civex_used_bytes == null
                  ? '—'
                  : formatBytes(vol.civex_used_bytes)
              }
            />
          ))}
        </div>
      )}
    </WidgetCard>
  )
}
