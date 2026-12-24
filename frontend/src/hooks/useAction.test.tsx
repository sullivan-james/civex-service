import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { expect, it, vi } from 'vitest'
import { ToastProvider } from '../components/ui/ToastProvider'
import { useAction, useToldAction, useUndo } from './useAction'

function setup<T>(hook: () => T) {
  const qc = new QueryClient()
  let answer = () => {}
  const asked = vi
    .spyOn(qc, 'invalidateQueries')
    .mockImplementation(() => new Promise((r) => (answer = r)))
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <ToastProvider>{children}</ToastProvider>
    </QueryClientProvider>
  )
  return {
    qc,
    keys: () => asked.mock.calls.map(([f]) => f?.queryKey),
    answer: () => answer(),
    ...renderHook(hook, { wrapper }),
  }
}

it('calls the function with what it was given and nothing else', async () => {
  const fn = vi.fn(async (n: number) => n + 1)
  const done = vi.fn()
  const { result, keys, qc } = setup(() =>
    useAction(fn, { stale: ['a', ['b', 1]], answers: ['n'], done }),
  )
  await act(() => result.current.mutateAsync(1))
  expect(fn.mock.calls).toEqual([[1]])
  expect(done).toHaveBeenCalledWith(2, 1)
  expect(qc.getQueryData(['n'])).toBe(2)
  expect(keys()).toEqual([['a'], ['b', 1]])
})

it('is not over until what it reloads has been read again', async () => {
  const { result, answer } = setup(() =>
    useAction(async () => 1, { reload: ['a'] }),
  )
  let over = false
  act(() => void result.current.mutateAsync().then(() => (over = true)))
  await waitFor(() => expect(result.current.isPending).toBe(true))
  await act(() => new Promise((r) => setTimeout(r, 5)))
  expect(over).toBe(false)
  answer()
  await waitFor(() => expect(over).toBe(true))
})

it('asks again after a failure only what it says to', async () => {
  const no = async () => Promise.reject(new Error('No.'))
  const { result, keys } = setup(() => [
    useAction(no, { stale: ['a'], staleOnError: ['b'] }),
    useAction(no, { stale: ['c'], always: true }),
    useAction(no, { stale: ['d'] }),
  ])
  for (const a of result.current)
    await act(() => a.mutateAsync().catch(() => {}))
  expect(keys()).toEqual([['b'], ['c']])
})

it('says what it did, and why it could not', async () => {
  const { result } = setup(() =>
    useToldAction(
      async (n: number) => {
        if (n < 0) throw new Error('Too few.')
        return n
      },
      { said: (n) => `Did ${n}`, toastErrors: true },
    ),
  )
  await act(() => result.current.mutateAsync(3))
  expect(screen.getByText('Did 3')).toBeInTheDocument()
  await act(() => result.current.mutateAsync(-1).catch(() => {}))
  expect(screen.getByText('Too few.')).toBeInTheDocument()
})

it('offers Undo only where there is one', async () => {
  const { result, keys } = setup(() => useUndo(['a']))
  expect(result.current(undefined, 'Back')).toEqual({ action: undefined })
  const undo = vi.fn(async () => {})
  await act(async () => result.current(undo, 'Back').action?.onClick())
  expect(undo).toHaveBeenCalled()
  expect(keys()).toEqual([['a']])
  expect(screen.getByText('Back')).toBeInTheDocument()
})
