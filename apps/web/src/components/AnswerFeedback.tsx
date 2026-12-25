import { useState, type FormEvent } from 'react'
import { ThumbsDown, ThumbsUp } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { clearFeedback, setFeedback, type ChatMessage, type Feedback } from '../api'

// The reader's own verdict on an answer; the same thumb again takes it back. A thumb down asks,
// without insisting, what was wrong.
export default function AnswerFeedback({ message: m }: { message: ChatMessage }) {
  const [given, setGiven] = useState<Feedback | null>(m.feedback ?? null)
  const [comment, setComment] = useState<string | null>(null) // the open comment field
  const [busy, setBusy] = useState(false)

  async function save(next: Feedback | null) {
    setBusy(true)
    try {
      if (next) await setFeedback(m.session_id, m.id, next)
      else await clearFeedback(m.session_id, m.id)
      setGiven(next)
      return true
    } catch (e) {
      toast.error(`Could not save your feedback: ${(e as Error).message}`)
      return false
    } finally {
      setBusy(false)
    }
  }

  async function press(value: Feedback['value']) {
    const next = given?.value === value ? null : { value, comment: '' }
    if (await save(next)) setComment(next?.value === 'down' ? '' : null)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (await save({ value: 'down', comment: (comment ?? '').trim() })) setComment(null)
  }

  return (
    <>
      <span className="flex items-center" role="group" aria-label="Was this answer right?">
        {(['up', 'down'] as const).map((value) => {
          const Icon = value === 'up' ? ThumbsUp : ThumbsDown
          const on = given?.value === value
          const label = value === 'up' ? 'Good answer' : 'Bad answer'
          return (
            <Button
              key={value}
              type="button"
              size="xs"
              variant="ghost"
              aria-label={label}
              aria-pressed={on}
              title={label}
              disabled={busy}
              className={on ? 'text-foreground' : 'text-muted-foreground'}
              onClick={() => void press(value)}
            >
              <Icon aria-hidden className={on ? 'fill-current' : undefined} />
            </Button>
          )
        })}
      </span>
      {comment !== null && (
        <form className="flex w-full max-w-lg items-center gap-2" onSubmit={(e) => void submit(e)}>
          <Input
            aria-label="What was wrong?"
            placeholder="What was wrong? (optional)"
            maxLength={1000}
            className="h-8"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
          />
          <Button
            type="submit"
            size="sm"
            variant="secondary"
            disabled={busy || comment.trim() === ''}
          >
            Send comment
          </Button>
        </form>
      )}
    </>
  )
}
