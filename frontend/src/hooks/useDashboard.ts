import { useQuery } from '@tanstack/react-query'
import {
  dashboardApi,
  type CardRecords,
  type DashboardCard,
} from '../api/dashboard'
import type { Chart } from '../api/schemas'
import { newChartId, storedChart } from '../utils/charts'
import { useAction, useToldAction } from './useAction'

/** The Analytics page's cards, shared by everyone in the project. */
export function useDashboard() {
  return useQuery({ queryKey: ['dashboard'], queryFn: dashboardApi.get })
}

/** Save the page's cards (the whole list, in order). */
export const useSaveDashboard = () =>
  useAction(dashboardApi.save, { answers: ['dashboard'] })

/** A card as it is saved: what the page keeps, without what it shows. */
export function storedCard(card: DashboardCard): DashboardCard {
  const out: DashboardCard = { id: card.id, kind: card.kind, size: card.size }
  if (card.title) out.title = card.title
  if (card.chart && card.records) {
    out.chart = storedChart({ ...card.chart, id: card.id })
    const r = card.records
    out.records = { schema: r.schema }
    if (r.collection) out.records.collection = r.collection
    if (r.within) out.records.within = r.within
    if (r.search) out.records.search = r.search
    if (r.filter) out.records.filter = r.filter
  }
  if (card.widget) out.widget = card.widget
  return out
}

/** **Add to Analytics page**: put a chart, with the records it counts now,
 * at the end of the page (read fresh, so nobody else's edit is lost). */
export const useAddToAnalytics = () =>
  useToldAction(
    async (card: { chart: Chart; title: string; records: CardRecords }) => {
      const page = await dashboardApi.get()
      return dashboardApi.save([
        ...page.cards.map(storedCard),
        storedCard({ id: newChartId(), kind: 'chart', size: 'small', ...card }),
      ])
    },
    {
      answers: ['dashboard'],
      said: 'Added to Analytics',
      toastErrors: true,
    },
  )
