import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SavedViewBar } from './SavedViewBar'
import type { FilesLayout, View } from '../../api/views'

const view = (layout: FilesLayout): View => ({
  id: 'v1',
  schema_id: 's',
  schema_name: 'selection',
  name: 'Tables',
  columns: ['selection_table'],
  filter_tree: null,
  sort: [],
  files_layout: layout,
})

function renderIt(
  layout: FilesLayout | undefined,
  onFilesLayout?: (l: FilesLayout) => void,
) {
  const active = view(layout ?? 'tree')
  render(
    <SavedViewBar
      views={[active]}
      activeView={active}
      modified={false}
      hasSelection
      onApply={() => {}}
      onClear={() => {}}
      onSave={() => {}}
      onSaveAs={() => {}}
      onRename={() => {}}
      onDelete={() => {}}
      filesLayout={layout}
      onFilesLayout={onFilesLayout}
      pending={false}
      error={null}
    />,
  )
}

const openMenu = () =>
  userEvent.click(
    screen.getByRole('button', { name: /manage saved filter tables/i }),
  )

describe('a saved view’s files layout', () => {
  it('offers the other layout to a view that arranges files by record', async () => {
    const choose = vi.fn()
    renderIt('tree', choose)
    await openMenu()

    expect(
      screen.queryByRole('menuitem', {
        name: /export files: a folder for each record/i,
      }),
    ).toBeNull()
    await userEvent.click(
      screen.getByRole('menuitem', {
        name: /export files: all in one folder/i,
      }),
    )

    expect(choose).toHaveBeenCalledWith('flat')
  })

  it('no longer offers grouping by kind, but keeps a view that has it', async () => {
    const choose = vi.fn()
    renderIt('grouped', choose)
    await openMenu()

    expect(
      screen.queryByRole('menuitem', {
        name: /export files: grouped by kind/i,
      }),
    ).toBeNull()
    await userEvent.click(
      screen.getByRole('menuitem', {
        name: /export files: a folder for each record/i,
      }),
    )

    expect(choose).toHaveBeenCalledWith('tree')
  })

  it('offers the way back for a flat one', async () => {
    const choose = vi.fn()
    renderIt('flat', choose)
    await openMenu()

    await userEvent.click(
      screen.getByRole('menuitem', {
        name: /export files: a folder for each record/i,
      }),
    )

    expect(choose).toHaveBeenCalledWith('tree')
  })

  it('says nothing about files where the records have none', async () => {
    renderIt(undefined, undefined)
    await openMenu()

    expect(screen.queryByRole('menuitem', { name: /export files/i })).toBeNull()
    expect(screen.getByRole('menuitem', { name: /rename…/i })).toBeTruthy()
  })
})

describe('a saved filter’s dialogs', () => {
  function renderBar(props: {
    pending?: boolean
    error?: unknown
    onSaveAs?: (name: string, done: () => void) => void
  }) {
    const active = view('tree')
    render(
      <SavedViewBar
        views={[active]}
        activeView={active}
        modified={false}
        hasSelection
        onApply={() => {}}
        onClear={() => {}}
        onSave={() => {}}
        onSaveAs={props.onSaveAs ?? (() => {})}
        onRename={() => {}}
        onDelete={() => {}}
        pending={props.pending ?? false}
        error={props.error ?? null}
      />,
    )
  }

  it('a dialog just opened does not show the failure of an earlier one', async () => {
    renderBar({ error: new Error('That name is taken') })
    await openMenu()
    await userEvent.click(screen.getByRole('menuitem', { name: 'Rename…' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).not.toHaveTextContent('That name is taken')
    // once it has been tried, what went wrong is said
    await userEvent.click(screen.getByRole('button', { name: 'Rename' }))
    expect(dialog).toHaveTextContent('That name is taken')
  })

  it('Enter does not save again while a save is under way', async () => {
    const onSaveAs = vi.fn()
    renderBar({ pending: true, onSaveAs })
    await userEvent.click(
      screen.getByRole('button', { name: /save this filter/i }),
    )
    await userEvent.type(screen.getByRole('textbox'), 'Mine{Enter}')
    expect(onSaveAs).not.toHaveBeenCalled()
  })
})
