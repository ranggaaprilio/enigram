import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import { useAccess } from '../access'
import {
  getWeakAnswers,
  messageOf,
  type WeakAnswer,
  type WeakAnswers,
  type WeakReason,
} from '../api'
import { formatTime } from '../format'
import { noteOnSymbol } from '../notes'
import Empty from '@/components/Empty'
import ErrorAlert from '@/components/ErrorAlert'
import Loading from '@/components/Loading'
import PageHeader from '@/components/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { WsLink } from '@/workspace'

const WINDOWS = [7, 30, 90] as const
const REASONS: { key: WeakReason; label: string }[] = [
  { key: 'down', label: 'Thumb down' },
  { key: 'unanswered', label: 'Not answered' },
  { key: 'unsupported', label: 'No source' },
  { key: 'partly', label: 'Partly backed' },
]
const NO_REPO = 'No repository read'

function reasonText(a: WeakAnswer, reason: WeakReason): string {
  if (reason === 'down') return a.down > 1 ? `${a.down} thumbs down` : 'Thumb down'
  if (reason === 'unanswered') return 'Not answered'
  const n = reason === 'unsupported' ? a.unsupported : a.partly
  const what = reason === 'unsupported' ? 'without a source' : 'only partly backed'
  return `${n} of ${a.sentences} sentences ${what}`
}

// Newest first inside each group; the group with the most answers first.
function byRepo(items: WeakAnswer[]): [string, WeakAnswer[]][] {
  const groups = new Map<string, WeakAnswer[]>()
  for (const a of items) {
    const name = a.repos.join(' + ') || NO_REPO
    groups.set(name, [...(groups.get(name) ?? []), a])
  }
  return [...groups].sort(([, a], [, b]) => b.length - a.length)
}

// plans/improve-2-onboarding-feedback.md, 2.2: where a note or a document is missing. For
// maintainers, who can write it.
export default function WeakAnswersPage() {
  const access = useAccess()
  const allowed = access.can('maintainer')
  const [params, setParams] = useSearchParams()
  const asked = Number(params.get('days'))
  const days = (WINDOWS as readonly number[]).includes(asked) ? asked : 30
  const show = REASONS.find((r) => r.key === params.get('show'))?.key ?? null
  const [found, setFound] = useState<WeakAnswers | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!allowed) return
    let current = true
    setError(null)
    getWeakAnswers(days)
      .then((f) => current && setFound(f))
      .catch((e) => current && setError(messageOf(e)))
    return () => {
      current = false
    }
  }, [allowed, days])

  function set(name: string, value: string | null) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    setParams(next, { replace: true })
  }

  if (!allowed) return <Empty>Only a maintainer sees the weak answers.</Empty>
  const fresh = found?.days === days ? found : null
  const items = (fresh?.items ?? []).filter((a) => !show || a.reasons.includes(show))
  return (
    <section>
      <PageHeader
        title="Weak answers"
        description="Questions the sources did not answer well: where a note or a document is missing."
        action={
          <div role="group" aria-label="Period" className="flex gap-1">
            {WINDOWS.map((d) => (
              <Button
                key={d}
                type="button"
                size="sm"
                variant={d === days ? 'default' : 'secondary'}
                aria-pressed={d === days}
                onClick={() => set('days', d === 30 ? null : String(d))}
              >
                {d} days
              </Button>
            ))}
          </div>
        }
      />
      {error && <ErrorAlert retry={!fresh}>{error}</ErrorAlert>}
      {!fresh && !error && <Loading rows={6} />}
      {fresh && fresh.items.length === 0 && <Empty>No weak answers in the last {days} days.</Empty>}
      {fresh && fresh.items.length > 0 && (
        <>
          <div role="group" aria-label="Reason" className="mb-4 flex flex-wrap gap-1">
            {[{ key: null, label: 'All' }, ...REASONS].map(({ key, label }) => (
              <Button
                key={label}
                type="button"
                size="sm"
                variant={key === show ? 'default' : 'secondary'}
                aria-pressed={key === show}
                onClick={() => set('show', key)}
              >
                {label} ({fresh.items.filter((a) => !key || a.reasons.includes(key)).length})
              </Button>
            ))}
          </div>
          {fresh.truncated && (
            <p className="mt-0 mb-4 text-[13px] text-muted-foreground">
              Only the newest {fresh.items.length} are shown; pick a shorter period.
            </p>
          )}
          {items.length === 0 && <Empty>None for this reason.</Empty>}
          <div className="flex flex-col gap-8">
            {byRepo(items).map(([repo, answers]) => (
              <Group key={repo} repo={repo} answers={answers} />
            ))}
          </div>
        </>
      )}
    </section>
  )
}

function Group({ repo, answers }: { repo: string; answers: WeakAnswer[] }) {
  return (
    <section aria-label={repo}>
      <h2 className="mt-0 mb-2 [overflow-wrap:anywhere]">
        {repo} <span className="font-normal text-muted-foreground">({answers.length})</span>
      </h2>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Question</TableHead>
            <TableHead>Why</TableHead>
            <TableHead>Time</TableHead>
            <TableHead>
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {answers.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="max-w-md align-top whitespace-normal">
                <WsLink to={`/trace/${a.id}`} className="[overflow-wrap:anywhere]">
                  {a.question}
                </WsLink>
                {a.comments.map((comment, i) => (
                  <p
                    key={i}
                    className="mt-1 mb-0 text-[13px] [overflow-wrap:anywhere] text-muted-foreground"
                  >
                    “{comment}”
                  </p>
                ))}
              </TableCell>
              <TableCell className="align-top whitespace-normal">
                <div className="flex flex-wrap gap-1">
                  {a.reasons.map((r) => (
                    <Badge key={r} variant="secondary">
                      {reasonText(a, r)}
                    </Badge>
                  ))}
                </div>
              </TableCell>
              <TableCell className="align-top whitespace-nowrap text-muted-foreground">
                {formatTime(a.created_at)}
              </TableCell>
              <TableCell className="align-top whitespace-nowrap">
                <WsLink to={a.target ? noteOnSymbol(a.target) : '/knowledge?tab=notes'}>
                  Write a note
                </WsLink>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </section>
  )
}
