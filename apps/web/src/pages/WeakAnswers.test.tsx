import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Role, WeakAnswer } from '../api'
import { asRole } from '../test/access'
import { mockFetch } from '../test/mockFetch'
import WeakAnswersPage from './WeakAnswers'

const answer = (id: number, over: Partial<WeakAnswer>): WeakAnswer => ({
  id,
  source: 'chat',
  question: `Question ${id}`,
  created_at: '2026-12-26T08:00:00Z',
  found: true,
  sentences: 4,
  unsupported: 0,
  partly: 0,
  repos: ['org-app'],
  target: null,
  down: 0,
  comments: [],
  reasons: [],
  ...over,
})
const ITEMS = [
  answer(9, { reasons: ['down'], down: 2, comments: ['Wrong file'], target: '1:src/a.ts#A.run' }),
  answer(8, { reasons: ['unanswered'], found: false, sentences: 0, repos: [] }),
  answer(7, { reasons: ['unsupported', 'partly'], unsupported: 2, partly: 1 }),
]
const body = (items: WeakAnswer[], days = 30, truncated = false) => ({
  body: { days, since: '2026-11-27', truncated, items },
})

function renderAs(role: Role, routes: Parameters<typeof mockFetch>[0], url = '/weak-answers') {
  const fetch = mockFetch(routes)
  render(
    asRole(
      role,
      <MemoryRouter initialEntries={[url]}>
        <WeakAnswersPage />
      </MemoryRouter>,
    ),
  )
  return fetch
}
const LIST = 'GET /api/stats/weak-answers?days=30'

describe('Weak answers', () => {
  it('is for maintainers only', () => {
    const fetch = renderAs('contributor', {})
    expect(screen.getByText('Only a maintainer sees the weak answers.')).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })

  it('groups by repository and leads to the trace and a note', async () => {
    renderAs('maintainer', { [LIST]: body(ITEMS) })

    const app = await screen.findByRole('region', { name: 'org-app' })
    const none = screen.getByRole('region', { name: 'No repository read' })
    expect(within(app).getByRole('link', { name: 'Question 9' })).toHaveAttribute(
      'href',
      '/trace/9',
    )
    expect(within(app).getByText('2 thumbs down')).toBeInTheDocument()
    expect(within(app).getByText('“Wrong file”')).toBeInTheDocument()
    expect(within(app).getByText('2 of 4 sentences without a source')).toBeInTheDocument()
    expect(within(app).getByText('1 of 4 sentences only partly backed')).toBeInTheDocument()
    expect(within(none).getByText('Not answered')).toBeInTheDocument()
    expect(within(app).getAllByRole('link', { name: 'Write a note' })[0]).toHaveAttribute(
      'href',
      '/knowledge?tab=notes&target_kind=symbol&repo=1&target_ref=src%2Fa.ts%23A.run',
    )
    expect(within(none).getByRole('link', { name: 'Write a note' })).toHaveAttribute(
      'href',
      '/knowledge?tab=notes',
    )
  })

  it('keeps one reason, with how many answers have each', async () => {
    renderAs('maintainer', { [LIST]: body(ITEMS) })

    await userEvent.click(await screen.findByRole('button', { name: 'Not answered (1)' }))

    expect(screen.getByRole('link', { name: 'Question 8' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Question 9' })).toBeNull()
    expect(screen.getByRole('button', { name: 'All (3)' })).toBeInTheDocument()
  })

  it('asks again for another period and says when the list is cut', async () => {
    renderAs('admin', {
      [LIST]: body([]),
      'GET /api/stats/weak-answers?days=90': body(ITEMS, 90, true),
    })
    expect(await screen.findByText('No weak answers in the last 30 days.')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: '90 days' }))

    expect(await screen.findByText(/Only the newest 3 are shown/)).toBeInTheDocument()
  })
})
