import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { Role, Term } from '../api'
import { asRole } from '../test/access'
import { mockFetch, type Reply } from '../test/mockFetch'
import Glossary from './Glossary'

const term = (id: number, overrides: Partial<Term> = {}): Term => ({
  id,
  name: `Term ${id}`,
  description: '',
  synonyms: [],
  status: 'proposed',
  generation_status: 'ok',
  links: [],
  author: 'term-drafts',
  verified_by: null,
  verified_at: null,
  created_at: '2026-12-12T10:00:00Z',
  updated_at: '2026-12-12T10:00:00Z',
  ...overrides,
})

const ROWS = [
  term(2, {
    name: 'Reset date',
    status: 'verified',
    verified_by: 'lead',
    description: 'Data before it is hidden from reports.',
    synonyms: ['resetAt'],
    links: [
      {
        kind: 'symbol',
        ref: 'src/queries/website.ts#resetWebsite',
        repo_id: 1,
        method: 'llm_pick',
      },
    ],
  }),
  term(1, { name: 'Share link', generation_status: 'fallback' }),
]

function renderAs(role: Role, routes: Record<string, Reply> = {}) {
  const fetch = mockFetch({ 'GET /api/terms': { body: ROWS }, ...routes })
  render(
    asRole(
      role,
      <MemoryRouter initialEntries={['/knowledge?tab=glossary']}>
        <Glossary />
      </MemoryRouter>,
    ),
  )
  return fetch
}

const item = async (name: string) => (await screen.findByText(name)).closest('li')!
const calls = (fetch: ReturnType<typeof mockFetch>) =>
  fetch.mock.calls.map(([url, init]) => `${init?.method ?? 'GET'} ${url}`)

describe('Glossary', () => {
  it('shows terms with synonyms, links and how each link was made', async () => {
    renderAs('viewer')
    const reset = await item('Reset date')
    expect(within(reset).getByText('resetAt')).toBeInTheDocument()
    expect(within(reset).getByText('Data before it is hidden from reports.')).toBeInTheDocument()
    const link = within(reset).getByRole('link', { name: 'src/queries/website.ts#resetWebsite' })
    expect(link.getAttribute('href')).toContain('symbol=src%2Fqueries%2Fwebsite.ts%23resetWebsite')
    expect(within(reset).getByText(/model pick/)).toBeInTheDocument()
    expect(within(await item('Share link')).getByText('code name')).toBeInTheDocument()
    // a viewer reads only
    expect(screen.queryByRole('button', { name: 'New term' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Verify' })).toBeNull()
  })

  it('lets a maintainer verify a proposed term', async () => {
    const fetch = renderAs('maintainer', {
      'PATCH /api/terms/1': { body: term(1, { status: 'verified' }) },
    })
    const share = await item('Share link')
    expect(within(await item('Reset date')).queryByRole('button', { name: 'Verify' })).toBeNull()

    await userEvent.click(within(share).getByRole('button', { name: 'Verify' }))

    await waitFor(() => expect(calls(fetch)).toContain('PATCH /api/terms/1'))
    const patch = fetch.mock.calls.find(([url]) => url === '/api/terms/1')!
    expect(JSON.parse(String(patch[1]!.body))).toEqual({ status: 'verified' })
  })

  it('lets a contributor propose a term and edit only proposed ones', async () => {
    const fetch = renderAs('contributor', {
      'POST /api/terms': { status: 201, body: term(3, { name: 'Team owner' }) },
    })
    expect(within(await item('Reset date')).queryByRole('button', { name: 'Edit' })).toBeNull()
    expect(within(await item('Share link')).getByRole('button', { name: 'Edit' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()

    await userEvent.click(screen.getByRole('button', { name: 'New term' }))
    await userEvent.type(screen.getByLabelText('Name'), 'Team owner')
    await userEvent.type(screen.getByLabelText(/Other words/), 'owner, , team admin')
    await userEvent.click(screen.getByRole('button', { name: 'Propose term' }))

    await waitFor(() => expect(calls(fetch)).toContain('POST /api/terms'))
    const post = fetch.mock.calls.find(([, init]) => init?.method === 'POST')!
    expect(JSON.parse(String(post[1]!.body))).toEqual({
      name: 'Team owner',
      description: '',
      synonyms: ['owner', 'team admin'],
    })
  })

  it('searches by words', async () => {
    const fetch = renderAs('viewer', { 'GET /api/terms?q=reset': { body: [ROWS[0]] } })
    await item('Share link')

    await userEvent.type(screen.getByLabelText('Search terms'), 'reset')

    await waitFor(() => expect(calls(fetch)).toContain('GET /api/terms?q=reset'))
    await waitFor(() => expect(screen.queryByText('Share link')).toBeNull())
  })
})
