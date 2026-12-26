import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { useParams } from 'react-router'
import { WsLink } from '@/workspace'
import { ArrowLeft, ChevronRight, RefreshCw } from 'lucide-react'
import Empty from '@/components/Empty'
import Loading from '@/components/Loading'
import ErrorAlert from '@/components/ErrorAlert'
import PageHeader from '@/components/PageHeader'
import StatusBadge from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useAccess } from '../access'
import {
  ApiError,
  type AgentStep,
  getQuery,
  listQueries,
  messageOf,
  type QueryRecord,
  type QuerySummary,
  type RouteDecision,
  type Source,
  type Timings,
} from '../api'
import Answer from '../components/Answer'
import { formatSecs, formatTime, modeLabel } from '../format'

function outcome(q: QuerySummary): ReactNode {
  if (q.error) return <StatusBadge status="failed">error</StatusBadge>
  if (q.found === false) return <StatusBadge status="queued">no context</StatusBadge>
  return <StatusBadge status="indexed">found</StatusBadge>
}

export function TraceList() {
  const everyone = useAccess().can('maintainer')
  const [rows, setRows] = useState<QuerySummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setRows(await listQueries(50))
      setError(null)
    } catch (e) {
      setError(messageOf(e))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <section>
      <PageHeader
        title="Trace"
        description={
          everyone
            ? 'Every question asked, with what was retrieved to answer it.'
            : "Your questions, with what was retrieved to answer them. A maintainer sees everyone's."
        }
        action={
          <Button type="button" variant="secondary" onClick={() => void load()}>
            <RefreshCw /> Refresh
          </Button>
        }
      />
      {error && <ErrorAlert retry={rows === null}>{error}</ErrorAlert>}
      {rows && rows.length === 0 && (
        <Empty
          action={
            <Button asChild size="sm" variant="secondary">
              <WsLink to="/chat" className="hover:no-underline">
                Ask a question
              </WsLink>
            </Button>
          }
        >
          No queries yet. Every question asked here, on the API or by an agent, shows up here.
        </Empty>
      )}
      {rows && rows.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>#</TableHead>
              <TableHead>Time</TableHead>
              <TableHead>Mode</TableHead>
              <TableHead>Result</TableHead>
              <TableHead>Duration</TableHead>
              <TableHead>Question</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((q) => (
              <TableRow key={q.id}>
                <TableCell>
                  <WsLink to={`/trace/${q.id}`}>#{q.id}</WsLink>
                </TableCell>
                <TableCell className="whitespace-nowrap">{formatTime(q.created_at)}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">
                  {modeLabel(q.mode)}
                </TableCell>
                <TableCell>{outcome(q)}</TableCell>
                <TableCell className="whitespace-nowrap">{formatSecs(q.query_secs)}</TableCell>
                <TableCell className="max-w-md truncate" title={q.question}>
                  {q.question}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  )
}

// Names open the Annotations page with a new note on that entity prefilled.
const noteLink = (kind: string, ref: string) => (
  <WsLink to={`/knowledge?tab=notes&target_kind=${kind}&target_ref=${encodeURIComponent(ref)}`}>
    {ref}
  </WsLink>
)

// A code source resolved to a graph symbol can be annotated; a human source opens its note.
function sourceLink(s: Source) {
  if (s.origin === 'code' && s.target) {
    const at = s.target.indexOf(':')
    const symbol = encodeURIComponent(s.target.slice(at + 1))
    const to = `/knowledge?tab=notes&target_kind=symbol&repo=${s.target.slice(0, at)}&target_ref=${symbol}`
    return <WsLink to={to}>Annotate</WsLink>
  }
  if (s.origin === 'human' && s.target) {
    return <WsLink to={`/knowledge?tab=notes&id=${s.target}`}>note#{s.target}</WsLink>
  }
  return null
}

function Section({
  title,
  count,
  open,
  children,
}: {
  title: string
  count: number
  open?: boolean // open at first; else only a short non-empty list is
  children: ReactNode
}) {
  return (
    <Collapsible
      defaultOpen={open ?? (count > 0 && count <= 10)}
      className="group my-3 rounded-md bg-card"
    >
      <CollapsibleTrigger className="flex w-full cursor-pointer items-center gap-2 px-5 py-4 text-left font-semibold tracking-[-0.3px]">
        <ChevronRight className="size-4 text-muted-foreground transition-transform group-data-[state=open]:rotate-90" />
        {title} ({count})
      </CollapsibleTrigger>
      {/* forceMount: closed sections stay in the DOM, as the old <details> did; Radix then
          leaves hiding to CSS on data-state. */}
      <CollapsibleContent forceMount className="px-2 pb-3 data-[state=closed]:hidden">
        {children}
      </CollapsibleContent>
    </Collapsible>
  )
}

// "route graph_flow → code (rule: http_route, flow_phrase)"
const ARG_CHARS = 120

// A tool call's arguments on one line: `repo=… query="website"`.
function argsText(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([key, value]) => {
      const text = typeof value === 'string' ? `"${value}"` : JSON.stringify(value)
      return `${key}=${text.length > ARG_CHARS ? `${text.slice(0, ARG_CHARS)}…` : text}`
    })
    .join(' ')
}

// What the answering agent searched and read, in order. Its document and code reads live here:
// the chunks, entities and relations below are the documents-only answer's.
function AgentSteps({ steps }: { steps: AgentStep[] }) {
  return (
    <Section title="Agent steps" count={steps.length} open>
      <ol className="m-0 flex list-none flex-col gap-1 px-3 py-1">
        {steps.map((step, i) => (
          <li key={i} className="flex items-baseline gap-3 text-[13px]">
            <span className="w-6 shrink-0 text-right text-muted-foreground tabular-nums">
              {i + 1}
            </span>
            <code className="shrink-0 rounded-sm bg-secondary px-1.5 text-[12px]">{step.tool}</code>
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{argsText(step.args)}</span>
            <span className="shrink-0 text-muted-foreground tabular-nums">
              {step.chars.toLocaleString()} chars
            </span>
          </li>
        ))}
      </ol>
    </Section>
  )
}

const STAGES = [
  ['rewrite', 'rewrite'],
  ['route', 'route'],
  ['documents', 'documents'],
  ['loop', 'agent loop'],
  ['repair', 'citation repair'],
  ['guard', 'guard'],
  ['verify', 'verify'],
] as const

// "total 9.1 s: agent loop 7.9 s (2 tool turns, final turn 3.1 s) · guard 0.8 s"
function timingsText(t: Timings): string {
  const stages = STAGES.filter(([key]) => t[key] != null).map(([key, label]) => {
    const turns = `${t.tool_turns} tool ${t.tool_turns === 1 ? 'turn' : 'turns'}`
    const inside = key === 'loop' ? ` (${turns}, final turn ${formatSecs(t.final_turn)})` : ''
    return `${label} ${formatSecs(t[key] ?? null)}${inside}`
  })
  return `total ${formatSecs(t.total)}${stages.length ? `: ${stages.join(' · ')}` : ''}`
}

function RouteLine({ route }: { route: RouteDecision }) {
  const rules = route.rules.length ? `: ${route.rules.join(', ')}` : ''
  return (
    <Badge variant="outline" className="text-muted-foreground">
      route {route.route} → {route.targets.join(' + ')} ({route.method}
      {rules})
    </Badge>
  )
}

export function TraceDetail() {
  const { id } = useParams()
  const valid = id !== undefined && /^\d+$/.test(id)
  const [record, setRecord] = useState<QueryRecord | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setRecord(null)
    setNotFound(false)
    setError(null)
    if (!valid) return
    // A slower response for the previous id must not replace this one.
    let current = true
    getQuery(Number(id))
      .then((r) => current && setRecord(r))
      .catch((e) => {
        if (!current) return
        if (e instanceof ApiError && e.status === 404) setNotFound(true)
        else setError(messageOf(e))
      })
    return () => {
      current = false
    }
  }, [id, valid])

  const back = (
    <WsLink to="/trace" className="mb-4 inline-flex items-center gap-1 text-sm">
      <ArrowLeft className="size-4" /> All queries
    </WsLink>
  )

  if (!valid || notFound) {
    return (
      <section>
        {back}
        <Empty>Query #{id} not found.</Empty>
      </section>
    )
  }
  if (error) return <ErrorAlert retry>{error}</ErrorAlert>
  if (!record) return <Loading rows={6} />

  const result = record.result
  const steps = result?.extra?.trace ?? []
  // An agent answer leaves the documents-only sections empty: hidden, not shown as a failed search.
  const shown = (count: number) => count > 0 || steps.length === 0
  return (
    <section>
      {back}
      <h1 className="mb-3">{record.question}</h1>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
        <span>
          #{record.id} · {formatTime(record.created_at)} · {modeLabel(record.mode)} ·{' '}
          {formatSecs(record.query_secs)} · {record.source}
        </span>
        {result?.extra?.route && <RouteLine route={result.extra.route} />}
        {result?.extra?.timings && <span>{timingsText(result.extra.timings)}</span>}
      </div>
      {record.error && <ErrorAlert>{record.error}</ErrorAlert>}
      {result && (
        <>
          <Answer result={{ ...result, verification: record.verification }} />
          <div className="mt-8">
            {steps.length > 0 && <AgentSteps steps={steps} />}
            {shown(result.chunks.length) && (
              <Section title="Chunks" count={result.chunks.length}>
                {result.chunks.map((c) => (
                  <div key={c.chunk_id} className="mx-3 my-3">
                    <div className="mb-1 text-[13px] text-muted-foreground">
                      [{c.ref}]{' '}
                      <code className="rounded-sm bg-secondary px-1.5 text-[12px]">
                        {c.chunk_id}
                      </code>
                    </div>
                    <pre className="rounded-md bg-background px-4 py-3 text-[13px] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">
                      {c.text}
                    </pre>
                  </div>
                ))}
              </Section>
            )}
            {shown(result.entities.length) && (
              <Section title="Entities" count={result.entities.length}>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Name</TableHead>
                      <TableHead>Type</TableHead>
                      <TableHead>Description</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {result.entities.map((e) => (
                      <TableRow key={e.name}>
                        <TableCell>{noteLink('entity', e.name)}</TableCell>
                        <TableCell>{e.type}</TableCell>
                        <TableCell>{e.description}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Section>
            )}
            {shown(result.relations.length) && (
              <Section title="Relations" count={result.relations.length}>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Source → Target</TableHead>
                      <TableHead>Keywords</TableHead>
                      <TableHead>Description</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {result.relations.map((r) => (
                      <TableRow key={`${r.source}\u0000${r.target}`}>
                        <TableCell>
                          {noteLink('entity', r.source)} → {noteLink('entity', r.target)}
                        </TableCell>
                        <TableCell>{r.keywords}</TableCell>
                        <TableCell>{r.description}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Section>
            )}
            <Section title="Sources" count={result.sources.length}>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Ref</TableHead>
                    <TableHead>Title</TableHead>
                    <TableHead>Section</TableHead>
                    <TableHead>Pages</TableHead>
                    <TableHead>Citation</TableHead>
                    <TableHead>Origin</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {result.sources.map((s) => (
                    <TableRow key={s.ref}>
                      <TableCell>[{s.ref}]</TableCell>
                      <TableCell>{s.title}</TableCell>
                      <TableCell>{s.section}</TableCell>
                      <TableCell>{s.pages}</TableCell>
                      <TableCell className="text-[13px] [overflow-wrap:anywhere]">
                        {s.citation}
                      </TableCell>
                      <TableCell>{s.origin}</TableCell>
                      <TableCell>{sourceLink(s)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Section>
          </div>
        </>
      )}
    </section>
  )
}
