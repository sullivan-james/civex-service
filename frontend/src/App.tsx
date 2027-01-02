import { lazy, Suspense } from 'react'
import { Routes, Route, Navigate, useParams } from 'react-router'
import Layout from './components/Layout'
import HomePage from './pages/HomePage'
import { useDateFormat } from './hooks/useDateFormat'
import { RouteErrorBoundary } from './components/RouteErrorBoundary'
import { Button } from './components/ui/Button'
import { Page } from './components/ui/Page'
import { EmptyState, LoadingState } from './components/ui/States'
import { Gated, GatedFollowsRemote } from './components/FeatureGate'
import { useHasFeature } from './hooks/useFeatures'
import { SETTINGS_SECTION_FEATURES } from './utils/features'
import { useLiveUpdates } from './hooks/useLiveUpdates'

const CollectionsPage = lazy(() => import('./pages/CollectionsPage'))
const CollectionDetailPage = lazy(() => import('./pages/CollectionDetailPage'))
const SchemasPage = lazy(() => import('./pages/SchemasPage'))
const SchemaDetailPage = lazy(() => import('./pages/SchemaDetailPage'))
const SchemaRecordsPage = lazy(() => import('./pages/SchemaRecordsPage'))
const ViewRedirect = lazy(() => import('./pages/ViewRedirect'))
const RecordDetailPage = lazy(() => import('./pages/RecordDetailPage'))
const ReleasesPage = lazy(() => import('./pages/ReleasesPage'))
const ReleasePage = lazy(() => import('./pages/ReleasePage'))
const CitationPage = lazy(() => import('./pages/CitationPage'))
const ReleaseCitationPage = lazy(() => import('./pages/ReleaseCitationPage'))
const ReleaseCodeFilePage = lazy(() => import('./pages/ReleaseCodeFilePage'))
const NewRecordPage = lazy(() => import('./pages/NewRecordPage'))
const ImportPage = lazy(() => import('./pages/ImportPage'))
const FileImportPage = lazy(() => import('./pages/FileImportPage'))
const FileImportRunPage = lazy(() => import('./pages/FileImportRunPage'))
const ConnectPage = lazy(() => import('./pages/ConnectPage'))
const WorkflowsPage = lazy(() => import('./pages/WorkflowsPage'))
const WorkflowEditorPage = lazy(() => import('./pages/WorkflowEditorPage'))
const WorkflowPage = lazy(() => import('./pages/WorkflowPage'))
const JobsPage = lazy(() => import('./pages/JobsPage'))
const HostedRunsPage = lazy(() => import('./pages/HostedRunsPage'))
const RunPage = lazy(() => import('./pages/RunPage'))
const StartRunPage = lazy(() => import('./pages/StartRunPage'))
const HealthPage = lazy(() => import('./pages/HealthPage'))
const AnalyticsPage = lazy(() => import('./pages/AnalyticsPage'))
/** The old Recently Deleted address: history showing what is deleted. */
const DELETED_VIEW = `/activity?activity.filter=${encodeURIComponent(
  JSON.stringify({
    and: [
      { field: 'now', op: 'eq', value: 'deleted' },
      { field: 'change', op: 'eq', value: 'delete' },
    ],
  }),
)}`
const ActivityPage = lazy(() => import('./pages/ActivityPage'))
const ExportsPage = lazy(() => import('./pages/ExportsPage'))
const ExportEditorPage = lazy(() => import('./pages/ExportEditorPage'))
const TerminalPage = lazy(() => import('./pages/TerminalPage'))
const AiPage = lazy(() => import('./pages/AiPage'))
const TrackedDrivePage = lazy(
  () => import('./components/settings/storage/TrackedDrivePage'),
)
const VolumePage = lazy(
  () => import('./components/settings/storage/VolumePage'),
)
const SettingsLayout = lazy(() => import('./pages/settings/SettingsLayout'))
const ThemeSection = lazy(() => import('./components/settings/ThemeSection'))
const DatabaseSection = lazy(
  () => import('./components/settings/DatabaseSection'),
)
const StorageSettings = lazy(
  () => import('./components/settings/storage/StorageSettings'),
)
const RetentionSection = lazy(
  () => import('./components/settings/RetentionSection'),
)
const SyncSection = lazy(() => import('./components/settings/SyncSection'))
const ExtensionSection = lazy(
  () => import('./components/host/ExtensionSection'),
)
const MembersSection = lazy(
  () => import('./components/settings/MembersSection'),
)
const UpdatesSection = lazy(
  () => import('./components/settings/UpdatesSection'),
)
const SyncReviewPage = lazy(() => import('./pages/SyncReviewPage'))
const MapSection = lazy(() => import('./components/settings/MapSection'))
const LogsSection = lazy(() => import('./components/settings/LogsSection'))
const AdvancedSection = lazy(
  () => import('./components/settings/AdvancedSection'),
)
const LegalPage = lazy(() => import('./pages/LegalPage'))

/** The editor's old address: the workflow's page is where it is edited now. */
function OldEdit() {
  const { stem = '', '*': rest = '' } = useParams()
  return (
    <Navigate
      replace
      to={`/workflows/${encodeURIComponent(stem)}${rest ? `/${rest}` : ''}`}
    />
  )
}

/** An address that is no page of the app (mistyped, or from an old link). */
function NoSuchPage() {
  return (
    <Page title="Page not found">
      <EmptyState
        title="There is no page at this address"
        message="It may have moved, or the link may be wrong."
        action={<Button to="/">Go to Home</Button>}
      />
    </Page>
  )
}

/** Runs made on this machine have the full list; where the host makes them,
 * the list is the host's (each run links to its page there). */
function RunsRoute({ detail }: { detail?: boolean }) {
  const has = useHasFeature()
  if (has('hosted_runs') && !has('local_workflows'))
    return detail ? <RunPage hosted /> : <HostedRunsPage />
  return (
    <Gated feature="local_workflows">
      {detail ? <RunPage hosted={false} /> : <JobsPage />}
    </Gated>
  )
}

export default function App() {
  // Every date on screen is written in the chosen pattern; reading it here
  // re-renders the whole app when it changes (nothing below is memoised).
  useDateFormat()
  // One stream of what changes, for every page (`hooks/useLiveUpdates`).
  useLiveUpdates()
  return (
    <Layout>
      <RouteErrorBoundary>
        <Suspense fallback={<LoadingState />}>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/collections" element={<CollectionsPage />} />
            <Route path="/collections/:id" element={<CollectionDetailPage />} />
            <Route path="/collections/:id/new" element={<NewRecordPage />} />
            <Route path="/collections/:id/import" element={<ImportPage />} />
            <Route path="/import" element={<ImportPage />} />
            <Route path="/import-files" element={<FileImportPage />} />
            <Route
              path="/import-files/runs/:id"
              element={<FileImportRunPage />}
            />
            <Route path="/connect" element={<ConnectPage />} />
            <Route
              path="/views"
              element={<Navigate replace to="/collections" />}
            />
            <Route path="/schemas" element={<SchemasPage />} />
            <Route path="/schemas/:id" element={<SchemaDetailPage />} />
            <Route path="/schemas/:id/views" element={<ViewRedirect />} />
            <Route
              path="/schemas/:id/records"
              element={<SchemaRecordsPage />}
            />
            <Route path="/schemas/:id/views/new" element={<ViewRedirect />} />
            <Route
              path="/schemas/:id/views/:viewName"
              element={<ViewRedirect />}
            />
            <Route path="/records/:id" element={<RecordDetailPage />} />
            <Route path="/records/:id/run/:stem" element={<StartRunPage />} />
            <Route
              path="/trash"
              element={<Navigate to={DELETED_VIEW} replace />}
            />
            <Route
              path="/workflows"
              element={
                <Gated feature="workflows">
                  <WorkflowsPage />
                </Gated>
              }
            />
            <Route
              path="/workflows/new"
              element={
                <Gated feature="workflows">
                  <WorkflowEditorPage isNew />
                </Gated>
              }
            >
              <Route path="start" element={null} />
              <Route path="setup" element={null} />
              <Route path="sample" element={null} />
              <Route path="steps/:n" element={null} />
            </Route>
            <Route
              path="/workflows/:stem"
              element={
                <Gated feature="workflows">
                  <WorkflowPage />
                </Gated>
              }
            >
              <Route path="start" element={null} />
              <Route path="setup" element={null} />
              <Route path="sample" element={null} />
              <Route path="steps/:n" element={null} />
            </Route>
            <Route path="/workflows/:stem/edit/*" element={<OldEdit />} />
            <Route path="/runs" element={<RunsRoute />} />
            <Route path="/runs/:id" element={<RunsRoute detail />} />
            <Route path="/analytics" element={<AnalyticsPage />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/activity" element={<ActivityPage />} />
            <Route path="/exports" element={<ExportsPage />} />
            <Route
              path="/releases"
              element={
                <Gated feature="releases">
                  <ReleasesPage />
                </Gated>
              }
            />
            <Route
              path="/citation"
              element={
                <Gated feature="releases">
                  <CitationPage />
                </Gated>
              }
            />
            <Route
              path="/releases/:name/citation"
              element={
                <Gated feature="releases">
                  <ReleaseCitationPage />
                </Gated>
              }
            />
            <Route
              path="/releases/:name/code/*"
              element={
                <Gated feature="releases">
                  <ReleaseCodeFilePage />
                </Gated>
              }
            />
            <Route
              path="/releases/:name"
              element={
                <Gated feature="releases">
                  <ReleasePage />
                </Gated>
              }
            />
            <Route path="/exports/new" element={<ExportEditorPage />} />
            <Route
              path="/exports/:schema/:name"
              element={<ExportEditorPage />}
            />
            <Route
              path="/sync/review"
              element={
                <GatedFollowsRemote>
                  <SyncReviewPage />
                </GatedFollowsRemote>
              }
            />
            {/* Legacy redirects */}
            <Route path="/jobs" element={<Navigate to="/runs" replace />} />
            <Route path="/jobs/:id" element={<Navigate to="/runs" replace />} />
            <Route
              path="/terminal"
              element={
                <Gated feature="terminal">
                  <TerminalPage />
                </Gated>
              }
            />
            <Route
              path="/ai"
              element={
                <Gated feature="ai">
                  <AiPage />
                </Gated>
              }
            />
            <Route
              path="/settings/storage/tracked/:key"
              element={
                <Gated feature={['settings', 'volumes', 'server_path_import']}>
                  <TrackedDrivePage />
                </Gated>
              }
            />
            <Route
              path="/settings/storage/volumes/:name"
              element={
                <Gated feature={['settings', 'volumes']}>
                  <VolumePage />
                </Gated>
              }
            />
            <Route
              path="/settings"
              element={
                <Gated feature="settings">
                  <SettingsLayout />
                </Gated>
              }
            >
              <Route
                path="appearance"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.appearance}>
                    <ThemeSection />
                  </Gated>
                }
              />
              <Route
                path="database"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.database}>
                    <DatabaseSection />
                  </Gated>
                }
              />
              <Route
                path="storage"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.storage}>
                    <StorageSettings />
                  </Gated>
                }
              />
              <Route
                path="retention"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.retention}>
                    <RetentionSection />
                  </Gated>
                }
              />
              <Route
                path="recently-deleted"
                element={<Navigate to="/settings/retention" replace />}
              />
              <Route
                path="members"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.members}>
                    <MembersSection />
                  </Gated>
                }
              />
              <Route path="sync" element={<SyncSection />} />
              <Route path="x/:id" element={<ExtensionSection />} />
              <Route
                path="map"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.map}>
                    <MapSection />
                  </Gated>
                }
              />
              <Route
                path="updates"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.updates}>
                    <UpdatesSection />
                  </Gated>
                }
              />
              <Route
                path="logs"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.logs}>
                    <LogsSection />
                  </Gated>
                }
              />
              <Route
                path="advanced"
                element={
                  <Gated feature={SETTINGS_SECTION_FEATURES.advanced}>
                    <AdvancedSection />
                  </Gated>
                }
              />
            </Route>
            {/* Legacy redirect — Storage lives under Settings */}
            <Route
              path="/storage"
              element={<Navigate to="/settings/storage" replace />}
            />
            <Route path="/legal" element={<LegalPage />} />
            <Route path="*" element={<NoSuchPage />} />
          </Routes>
        </Suspense>
      </RouteErrorBoundary>
    </Layout>
  )
}
