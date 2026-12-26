import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import type { Job, Role } from './api'
import { Toaster } from './components/ui/sonner'
import { JobWatchProvider, useJobWatch } from './jobs'
import { asRole } from './test/access'

const job = (changes: Partial<Job> = {}): Job => ({
  id: 7,
  kind: 'index_repo',
  payload: { url: 'https://github.com/org/app', trigger: 'manual' },
  status: 'running',
  result: null,
  error: null,
  created_at: '2026-12-26T08:00:00Z',
  started_at: null,
  finished_at: null,
  ...changes,
})

let active: Job[]
let ended: Job
let asked: string[]

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  active = []
  ended = job({ status: 'done' })
  asked = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      asked.push(url)
      return Response.json(url === '/api/jobs' ? active : ended)
    }),
  )
})
afterEach(() => {
  toast.dismiss()
  vi.useRealTimers()
})

const Where = () => <output aria-label="path">{useLocation().pathname}</output>
function Queue() {
  const { follow } = useJobWatch()
  return <button onClick={() => follow(job({ status: 'queued' }))}>Queue</button>
}

const shell = (page: string, role: Role) =>
  asRole(
    role,
    <MemoryRouter>
      <JobWatchProvider page={page}>
        <Queue />
        <Where />
      </JobWatchProvider>
      <Toaster />
    </MemoryRouter>,
  )
const open = (role: Role = 'maintainer', page = 'chat') => render(shell(page, role))
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const looks = () => asked.filter((u) => u === '/api/jobs').length

describe('the job watch', () => {
  it('asks once and does not poll while nothing runs', async () => {
    open()
    await wait(60_000)
    expect(looks()).toBe(1)
  })

  it('says on another page that an index is done, then stops asking', async () => {
    active = [job()]
    open()
    await wait(0)
    await wait(5000)
    expect(looks()).toBe(2)
    active = []
    await wait(5000)

    expect(await screen.findByText('org/app is indexed')).toBeInTheDocument()
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole('button', { name: 'Open Pipeline' }))
    expect(screen.getByLabelText('path')).toHaveTextContent('/pipeline')
    const before = looks()
    await wait(60_000)
    expect(looks()).toBe(before)
  })

  it('says what to do about a failure', async () => {
    active = [job()]
    ended = job({ status: 'failed', error: 'git clone failed: 401', fix: 'Check the token.' })
    open()
    await wait(0)
    active = []
    await wait(5000)

    expect(await screen.findByText('org/app could not be indexed')).toBeInTheDocument()
    expect(screen.getByText('Check the token.')).toBeInTheDocument()
  })

  it.each([
    ['done', 'maintainer', 0],
    ['failed', 'maintainer', 1],
    ['failed', 'viewer', 0],
  ] as const)('an automatic index that is %s, for a %s: %i toasts', async (status, role, count) => {
    const payload = { url: 'https://github.com/org/app', trigger: 'poll' }
    active = [job({ payload })]
    ended = job({ payload, status, error: 'x' })
    open(role)
    await wait(0)
    active = []
    await wait(5000)
    await wait(100) // a toast is drawn a moment later
    expect(asked).toContain('/api/jobs/7')
    expect(screen.queryAllByText(/^org\/app /)).toHaveLength(count)
  })

  it('follows a job a page just queued, also one the last list did not have yet', async () => {
    open()
    await wait(0)
    ended = job({ status: 'queued' })
    await userEvent
      .setup({ advanceTimers: vi.advanceTimersByTime })
      .click(screen.getByRole('button', { name: 'Queue' }))
    await wait(5000)
    expect(screen.queryByText(/^org\/app /)).toBeNull()
    ended = job({ status: 'done' })
    await wait(5000)
    expect(await screen.findByText('org/app is indexed')).toBeInTheDocument()
  })

  it('leaves the asking to Pipeline while that page is open', async () => {
    active = [job()]
    const { rerender } = open('maintainer', 'pipeline')
    await wait(20_000)
    expect(looks()).toBe(0)
    rerender(shell('chat', 'maintainer'))
    await wait(0)
    expect(looks()).toBe(1)
  })
})
