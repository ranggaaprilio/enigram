import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { QueryRecord, QuerySummary } from '../api'
import { asRole } from '../test/access'
import { mockFetch } from '../test/mockFetch'
import { TraceDetail, TraceList } from './Trace'

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/trace" element={<TraceList />} />
        <Route path="/trace/:id" element={<TraceDetail />} />
      </Routes>
    </MemoryRouter>,
  )
}

const summary = (id: number, changes: Partial<QuerySummary> = {}): QuerySummary => ({
  id,
  source: 'api',
  question: `Question ${id}?`,
  mode: 'mix',
  found: true,
  query_secs: 4.8,
  error: null,
  created_at: '2026-10-26T07:05:00Z',
  ...changes,
})

const record: QueryRecord = {
  ...summary(23),
  result: {
    question: 'Question 23?',
    answer: 'Mira Okafor [1].',
    sources: [{ ref: 1, title: 'Harbor', section: '-', pages: '', citation: 'Harbor | - | ' }],
    chunks: [{ ref: 1, chunk_id: 'chunk-abc', text: 'Mira Okafor designed the protocol.' }],
    entities: [{ name: 'Lighthouse Protocol', type: 'artifact', description: 'A protocol.' }],
    relations: [
      {
        source: 'Mira Okafor',
        target: 'Lighthouse Protocol',
        keywords: 'designed',
        description: 'd',
      },
    ],
    found: true,
    query_secs: 4.8,
    mode: 'mix',
  },
}

describe('Trace', () => {
  it('says what to do when there are no queries yet', async () => {
    mockFetch({ 'GET /api/queries?limit=50': { body: [] } })
    renderAt('/trace')
    expect(await screen.findByText(/No queries yet/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ask a question' })).toHaveAttribute('href', '/chat')
  })

  it.each([
    ['viewer', /Your questions/],
    ['maintainer', /Every question asked/],
  ] as const)('tells a %s whose questions these are', async (role, text) => {
    mockFetch({ 'GET /api/queries?limit=50': { body: [] } })
    render(
      asRole(
        role,
        <MemoryRouter>
          <TraceList />
        </MemoryRouter>,
      ),
    )
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('lists queries with their outcome', async () => {
    mockFetch({
      'GET /api/queries?limit=50': {
        body: [
          summary(3),
          summary(2, { found: false }),
          summary(1, { error: 'boom', found: null }),
        ],
      },
    })

    renderAt('/trace')

    expect(await screen.findByRole('link', { name: '#3' })).toHaveAttribute('href', '/trace/3')
    expect(screen.getByText('found')).toBeInTheDocument()
    expect(screen.getByText('no context')).toBeInTheDocument()
    expect(screen.getByText('error')).toBeInTheDocument()
  })

  it('shows chunks, entities and relations of one query', async () => {
    mockFetch({ 'GET /api/queries/23': { body: record } })

    renderAt('/trace/23')

    expect(await screen.findByText('Mira Okafor designed the protocol.')).toBeInTheDocument()
    expect(screen.getByText('chunk-abc')).toBeInTheDocument()
    expect(screen.getAllByText('Lighthouse Protocol').length).toBeGreaterThan(0)
    // Names open the Annotations page with a note on that entity prefilled.
    expect(screen.getByRole('link', { name: 'Mira Okafor' })).toHaveAttribute(
      'href',
      '/knowledge?tab=notes&target_kind=entity&target_ref=Mira%20Okafor',
    )
    expect(screen.getAllByRole('link', { name: 'Lighthouse Protocol' })[0]).toHaveAttribute(
      'href',
      '/knowledge?tab=notes&target_kind=entity&target_ref=Lighthouse%20Protocol',
    )
    expect(screen.getByText('Chunks (1)')).toBeInTheDocument()
  })

  it('keeps a long, collapsed section in the page until it is opened', async () => {
    const chunks = Array.from({ length: 11 }, (_, i) => ({
      ref: i + 1,
      chunk_id: `chunk-${i}`,
      text: `Chunk text ${i}.`,
    }))
    mockFetch({
      'GET /api/queries/23': { body: { ...record, result: { ...record.result, chunks } } },
    })

    renderAt('/trace/23')

    // jsdom loads no Tailwind, so check the state the `data-[state=closed]:hidden` class keys on.
    const chunk = await screen.findByText('Chunk text 0.')
    const region = chunk.closest('[data-slot="collapsible-content"]')
    expect(region).toHaveAttribute('data-state', 'closed')
    await userEvent.click(screen.getByRole('button', { name: 'Chunks (11)' }))
    expect(region).toHaveAttribute('data-state', 'open')
  })

  it('shows the router decision when the answer carries one', async () => {
    const route = {
      route: 'graph_flow',
      targets: ['code'],
      method: 'rule',
      rules: ['http_route', 'flow_phrase'],
      confidence: null,
    }
    mockFetch({
      'GET /api/queries/23': {
        body: { ...record, result: { ...record.result!, extra: { route } } },
      },
    })

    renderAt('/trace/23')

    expect(
      await screen.findByText('route graph_flow → code (rule: http_route, flow_phrase)'),
    ).toBeInTheDocument()
  })

  it("lists an agent answer's steps and hides the empty documents-only sections", async () => {
    const trace = [
      { tool: 'search_code', args: { repo: 'umami', query: 'website' }, chars: 1234 },
      { tool: 'read_file', args: { path: 'src/app/api/websites/route.ts' }, chars: 2400 },
    ]
    const agent = {
      ...record.result!,
      mode: 'enigram-agent' as const,
      chunks: [],
      entities: [],
      relations: [],
      extra: { trace },
    }
    mockFetch({ 'GET /api/queries/23': { body: { ...record, result: agent } } })

    renderAt('/trace/23')

    expect(await screen.findByText('Agent steps (2)')).toBeInTheDocument()
    expect(screen.getByText('repo="umami" query="website"')).toBeInTheDocument()
    expect(screen.getByText('path="src/app/api/websites/route.ts"')).toBeInTheDocument()
    expect(screen.getByText('1,234 chars')).toBeInTheDocument()
    for (const title of ['Chunks (0)', 'Entities (0)', 'Relations (0)'])
      expect(screen.queryByText(title)).toBeNull()
    expect(screen.getByText('Sources (1)')).toBeInTheDocument()
  })

  it('shows where the time went, without the stages that did not run', async () => {
    const timings = {
      total: 9.12,
      rewrite: null,
      route: null,
      documents: null,
      loop: 7.9,
      guard: 0.81,
      verify: null,
      final_turn: 3.1,
      tool_turns: 2,
    }
    const timed = { ...record.result!, extra: { timings } }
    mockFetch({ 'GET /api/queries/23': { body: { ...record, result: timed } } })

    renderAt('/trace/23')

    expect(
      await screen.findByText(
        'total 9.1 s: agent loop 7.9 s (2 tool turns, final turn 3.1 s) · guard 0.8 s',
      ),
    ).toBeInTheDocument()
  })

  it('shows the turn that added missing citations', async () => {
    const timings = {
      total: 9.9,
      rewrite: null,
      route: null,
      documents: null,
      loop: 7.9,
      repair: 1.5,
      guard: null,
      verify: null,
      final_turn: 3.1,
      tool_turns: 1,
    }
    const timed = { ...record.result!, extra: { timings } }
    mockFetch({ 'GET /api/queries/23': { body: { ...record, result: timed } } })

    renderAt('/trace/23')

    expect(await screen.findByText(/ · citation repair 1.5 s$/)).toBeInTheDocument()
  })

  it('keeps the empty sections of a documents answer, which searched and found nothing', async () => {
    const empty = { ...record.result!, chunks: [], entities: [], relations: [] }
    mockFetch({ 'GET /api/queries/23': { body: { ...record, result: empty } } })

    renderAt('/trace/23')

    expect(await screen.findByText('Chunks (0)')).toBeInTheDocument()
    expect(screen.queryByText(/Agent steps/)).toBeNull()
  })

  it('shows the stored error of a failed query', async () => {
    mockFetch({
      'GET /api/queries/9': {
        body: { ...summary(9, { error: 'Connection error.', found: null }), result: null },
      },
    })

    renderAt('/trace/9')

    expect(await screen.findByText('Connection error.')).toHaveClass('error-box')
  })

  it('says when a query does not exist', async () => {
    mockFetch({})

    renderAt('/trace/404')

    expect(await screen.findByText('Query #404 not found.')).toBeInTheDocument()
  })

  it('ignores a late response for a query the user already left', async () => {
    let finish5!: (response: Response) => void
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) =>
        url === '/api/queries/5'
          ? new Promise<Response>((resolve) => (finish5 = resolve))
          : Promise.resolve(Response.json({ ...record, id: 6, question: 'Question 6?' })),
      ),
    )
    render(
      <MemoryRouter initialEntries={['/trace/5']}>
        <Link to="/trace/6">next</Link>
        <Routes>
          <Route path="/trace/:id" element={<TraceDetail />} />
        </Routes>
      </MemoryRouter>,
    )

    await userEvent.click(screen.getByRole('link', { name: 'next' }))
    expect(await screen.findByRole('heading', { name: 'Question 6?' })).toBeInTheDocument()
    await act(async () => finish5(Response.json({ ...record, id: 5, question: 'Question 5?' })))

    expect(screen.getByRole('heading', { name: 'Question 6?' })).toBeInTheDocument()
  })

  it('rejects a non-numeric id without calling the API', () => {
    const fetch = mockFetch({})

    renderAt('/trace/abc')

    expect(screen.getByText('Query #abc not found.')).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })
})
