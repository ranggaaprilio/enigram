import { useEffect, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { useAccess } from '../access'
import {
  createTerm,
  deleteTerm,
  listTerms,
  messageOf,
  patchTerm,
  type Term,
  type TermPatch,
  type TermStatus,
} from '../api'
import { formatTime } from '../format'
import Empty from '@/components/Empty'
import ErrorAlert from '@/components/ErrorAlert'
import Loading from '@/components/Loading'
import StatusBadge from '@/components/StatusBadge'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { Textarea } from '@/components/ui/textarea'
import { WsLink } from '@/workspace'

const SEARCH_DELAY_MS = 300
const STATUSES: TermStatus[] = ['proposed', 'verified', 'rejected']
const METHODS = { human: 'chosen by a person', name_match: 'same name', llm_pick: 'model pick' }
const muted = 'text-[13px] text-muted-foreground'

const words = (text: string) =>
  text
    .split(',')
    .map((w) => w.trim())
    .filter(Boolean)

// Feature 3 (plans/ontology-features.md): the business words PM and QA use, what they mean, the
// other words for them, and where they live. A tab of Knowledge (`?tab=glossary`).
export default function Glossary() {
  const access = useAccess()
  const [params, setParams] = useSearchParams()
  const asked = params.get('status') ?? ''
  const status = (STATUSES as string[]).includes(asked) ? (asked as TermStatus) : undefined
  const [q, setQ] = useState(params.get('q') ?? '')
  const [rows, setRows] = useState<Term[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [adding, setAdding] = useState(false)

  function set(name: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(name, value)
    else next.delete(name)
    setParams(next, { replace: true })
  }

  const needle = q.trim()
  useEffect(() => {
    let current = true
    const timer = setTimeout(
      () => {
        listTerms({ q: needle, status })
          .then((found) => {
            if (!current) return
            setRows(found)
            setError(null)
          })
          .catch((e) => current && setError(messageOf(e)))
      },
      needle ? SEARCH_DELAY_MS : 0,
    )
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [needle, status, reload])

  const changed = () => setReload((n) => n + 1)
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input
          type="search"
          aria-label="Search terms"
          placeholder="A word, a synonym or part of a meaning"
          className="max-w-sm min-w-48 flex-1"
          value={q}
          onChange={(e) => {
            setQ(e.target.value)
            set('q', e.target.value.trim())
          }}
        />
        <NativeSelect
          size="sm"
          aria-label="Status"
          value={status ?? ''}
          onChange={(e) => set('status', e.target.value)}
        >
          <NativeSelectOption value="">Proposed and verified</NativeSelectOption>
          {STATUSES.map((s) => (
            <NativeSelectOption key={s} value={s}>
              {s[0].toUpperCase() + s.slice(1)}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        {access.can('contributor') && !adding && (
          <Button type="button" size="sm" onClick={() => setAdding(true)}>
            New term
          </Button>
        )}
      </div>
      {adding && (
        <TermForm
          submitLabel={access.can('maintainer') ? 'Add term' : 'Propose term'}
          onCancel={() => setAdding(false)}
          onSubmit={async (body) => {
            const term = await createTerm(body)
            toast.success(`${term.name} ${term.status === 'verified' ? 'added' : 'proposed'}`)
            setAdding(false)
            changed()
          }}
        />
      )}
      {error && <ErrorAlert retry={rows === null}>{error}</ErrorAlert>}
      {rows === null ? (
        !error && <Loading rows={4} />
      ) : rows.length === 0 ? (
        <Empty>
          {needle || status
            ? 'No term matches.'
            : 'No terms yet. Add one, or draft them from the flow summaries with `enigram terms draft`.'}
        </Empty>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {rows.map((t) => (
            <TermItem key={t.id} term={t} onChanged={changed} />
          ))}
        </ul>
      )}
    </div>
  )
}

function TermItem({ term, onChanged }: { term: Term; onChanged: () => void }) {
  const access = useAccess()
  const maintainer = access.can('maintainer')
  const [editing, setEditing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const canEdit = maintainer || (term.status === 'proposed' && access.can('contributor'))

  async function change(body: TermPatch, done: string) {
    try {
      await patchTerm(term.id, body)
      toast.success(`${term.name} ${done}`)
      setError(null)
      onChanged()
    } catch (e) {
      setError(messageOf(e))
    }
  }

  async function remove() {
    try {
      await deleteTerm(term.id)
      toast.success(`${term.name} deleted`)
      onChanged()
    } catch (e) {
      setError(messageOf(e))
    }
  }

  if (editing)
    return (
      <li>
        <TermForm
          term={term}
          submitLabel="Save"
          onCancel={() => setEditing(false)}
          onSubmit={async (body) => {
            await patchTerm(term.id, body)
            toast.success(`${body.name} saved`)
            setEditing(false)
            onChanged()
          }}
        />
      </li>
    )

  return (
    <li className="rounded-lg border p-4" data-testid={`term-${term.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">{term.name}</span>
        <StatusBadge status={term.status} />
        {term.generation_status === 'fallback' && (
          <Badge variant="outline" title="The draft had no usable name; this is the code name">
            code name
          </Badge>
        )}
        {term.synonyms.map((s) => (
          <Badge key={s} variant="secondary">
            {s}
          </Badge>
        ))}
      </div>
      {term.description && <p className="mt-2 mb-1">{term.description}</p>}
      {term.links.length > 0 && (
        <ul className={`m-0 mt-2 list-none p-0 ${muted}`} aria-label={`Where ${term.name} lives`}>
          {term.links.map((link) => (
            <li
              key={`${link.kind}:${link.repo_id}:${link.ref}`}
              className="[overflow-wrap:anywhere]"
            >
              {link.kind === 'symbol' && link.repo_id !== null ? (
                <WsLink
                  to={`/knowledge?repo=${link.repo_id}&symbol=${encodeURIComponent(link.ref)}`}
                >
                  {link.ref}
                </WsLink>
              ) : (
                <span>{link.ref}</span>
              )}{' '}
              · {METHODS[link.method]}
            </li>
          ))}
        </ul>
      )}
      <p className={`m-0 mt-2 ${muted}`}>
        By {term.author} · {formatTime(term.created_at)}
        {term.verified_by && ` · Verified by ${term.verified_by}`}
      </p>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {maintainer && term.status !== 'verified' && (
          <Button size="sm" onClick={() => change({ status: 'verified' }, 'verified')}>
            Verify
          </Button>
        )}
        {maintainer && term.status !== 'rejected' && (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => change({ status: 'rejected' }, 'rejected')}
          >
            Reject
          </Button>
        )}
        {canEdit && (
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
            Edit
          </Button>
        )}
        {maintainer &&
          (confirming ? (
            <>
              <span className={muted}>Delete {term.name} for good?</span>
              <Button size="sm" variant="destructive" onClick={remove}>
                Delete
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                Keep
              </Button>
            </>
          ) : (
            <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
              Delete
            </Button>
          ))}
      </div>
    </li>
  )
}

function TermForm(props: {
  term?: Term
  submitLabel: string
  onCancel: () => void
  onSubmit: (body: { name: string; description: string; synonyms: string[] }) => Promise<void>
}) {
  const [name, setName] = useState(props.term?.name ?? '')
  const [description, setDescription] = useState(props.term?.description ?? '')
  const [synonyms, setSynonyms] = useState(props.term?.synonyms.join(', ') ?? '')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      await props.onSubmit({ name: name.trim(), description, synonyms: words(synonyms) })
    } catch (err) {
      setError(messageOf(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mb-4 flex flex-col gap-3 rounded-lg border p-4">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="term-name">Name</Label>
        <Input id="term-name" value={name} onChange={(e) => setName(e.target.value)} required />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="term-description">Meaning</Label>
        <Textarea
          id="term-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="term-synonyms">Other words for it (comma-separated)</Label>
        <Input id="term-synonyms" value={synonyms} onChange={(e) => setSynonyms(e.target.value)} />
      </div>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy || !name.trim()}>
          {props.submitLabel}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={props.onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
