import { Check } from 'lucide-react'
import { useAccess } from '../access'
import type { Readiness } from '../api'
import { cn } from '@/lib/utils'
import { WsLink } from '@/workspace'

// A new workspace's way to its first answer; gone once it can answer and somebody asked.
export default function FirstSteps(props: { readiness: Readiness; failedJobs: number }) {
  const { ready, indexing, asked } = props.readiness
  const adds = useAccess().can('maintainer')
  if (ready && asked) return null
  const steps = [
    {
      name: 'Add a source',
      done: ready || indexing > 0,
      text: adds
        ? 'A Git repository, or documents to upload.'
        : 'A maintainer of this workspace adds a repository or documents.',
      to: '/pipeline',
      link: 'Open Pipeline',
    },
    {
      name: 'Wait until it is indexed',
      done: ready,
      text:
        indexing > 0
          ? 'Indexing now. A large repository can take a while.'
          : props.failedJobs > 0
            ? 'The last try failed: Pipeline says why.'
            : 'It starts by itself.',
      to: '/pipeline',
      link: 'See how far it is',
    },
    {
      name: 'Ask a question',
      done: asked,
      text: 'Chat suggests a few about your own code and documents.',
      to: '/chat',
      link: 'Open Chat',
    },
  ]
  const now = steps.findIndex((s) => !s.done)
  return (
    <section aria-labelledby="first-steps" className="mb-8 rounded-md bg-card px-5 py-4">
      <h2 id="first-steps" className="mt-0 mb-3">
        First steps
      </h2>
      <ol className="m-0 flex list-none flex-col gap-3 p-0">
        {steps.map((s, i) => (
          <li
            key={s.name}
            aria-current={i === now ? 'step' : undefined}
            className="flex items-start gap-3"
          >
            <span
              className={cn(
                'flex size-6 shrink-0 items-center justify-center rounded-full border text-[13px]',
                i === now && 'border-foreground font-semibold',
                s.done && 'text-success',
              )}
            >
              {s.done ? <Check className="size-3.5" aria-hidden /> : i + 1}
              {s.done && <span className="sr-only">Done</span>}
            </span>
            <span className={cn(i !== now && 'text-muted-foreground')}>
              <span className="font-medium">{s.name}</span>
              {i === now && (
                <span className="block text-[13px]">
                  {s.text} <WsLink to={s.to}>{s.link}</WsLink>
                </span>
              )}
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}
