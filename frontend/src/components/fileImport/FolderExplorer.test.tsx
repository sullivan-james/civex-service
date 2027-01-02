import { afterEach, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import { fileImportsApi } from '../../api/fileImports'
import { renderIn } from '../../test/render'
import { FolderExplorer } from './FolderExplorer'
import { EMPTY } from './plan'

afterEach(() => vi.restoreAllMocks())

it('says why the folder cannot be shown, not a spinner for ever', async () => {
  vi.spyOn(fileImportsApi, 'view').mockRejectedValue(
    new Error("That scan isn't here any more. Choose the folder again."),
  )
  renderIn(
    <FolderExplorer
      scan="s1"
      plan={EMPTY}
      schemas={[]}
      show=""
      onShow={() => {}}
    />,
  )
  expect(
    await screen.findByText(
      "That scan isn't here any more. Choose the folder again.",
    ),
  ).toHaveAttribute('role', 'alert')
})
