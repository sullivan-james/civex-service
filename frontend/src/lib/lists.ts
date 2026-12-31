import type { useListParams } from '../hooks/useListParams'

type List = ReturnType<typeof useListParams>

/** A table's sorting, for `<DataTable>`, kept in the address (`useListParams`). */
export const sorting = (list: List) => ({
  sort: list.sort
    ? { key: list.sort.field, direction: list.sort.dir }
    : undefined,
  onSortChange: list.toggleSort,
})

/** A list's page, for `<Pagination>`. */
export const paging = (list: List, total: number) => ({
  page: list.page,
  pageSize: list.size,
  total,
  onPage: (page: number) => list.set({ page }),
  onPageSize: (size: number) => list.set({ size }),
})
