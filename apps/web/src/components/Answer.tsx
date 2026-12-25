import { Children, cloneElement, isValidElement, useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, CircleDashed, Info } from 'lucide-react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import type { QueryResult, Source, VerificationView } from '../api'
import { sourceLabel } from '../format'
import CitedCodePanel from './CitedCodePanel'

// The per-sentence origin tags the API appends (domain/origin.py ORIGINS), and the verdict
// marker withMarks puts after them.
const TAG = /\[(code|summary|human|document|unsupported)\]|\[=(verified|unverified)\]/g
// A code citation, `path:start-end@sha` (domain/code.py CITATION).
const CITATION =
  /(?:[\w./@-]|\[\[[\w.-]+\]\]|\[[\w.-]+\]|\([\w.-]+\))+\.(?:tsx?|jsx?|[mc][jt]s|json|md|sql):\d+(?:-\d+)?@[0-9a-f]{7,40}/
const TAG_OR_CITATION = new RegExp(`${TAG.source}|(${CITATION.source})`, 'g')
const TAGS = /(?:\[(?:code|summary|human|document|unsupported)\])+/g
const FENCE = /^\s*(```|~~~)/
const HEADING = /^\s*#{1,6}\s/
const REFERENCES = /^\s*(#{1,6}\s*|\*\*)?references\b[\W_]*$/i

const VERDICT = {
  verified: { label: 'Verified: the cited source supports this sentence', Icon: Check },
  unverified: {
    label: 'Not verified: the cited source does not show all of this sentence',
    Icon: CircleDashed,
  },
}

// The answer with a verdict marker after the tags of each sentence that has a mark. The API
// lists the marks in the order of the tagged sentences (domain/origin.py tagged_sentences:
// not in code fences or headings, before the References heading); when the tags found here
// are not as many, the answer stays without marks rather than marking the wrong sentence.
export function withMarks(answer: string, marks: VerificationView['marks']): string {
  let n = 0
  let fence = ''
  let done = false
  const lines = answer.split('\n').map((line) => {
    if (done) return line
    if (!fence && REFERENCES.test(line)) {
      done = true
      return line
    }
    const marker = FENCE.exec(line)?.[1]
    if (marker && (!fence || marker === fence)) {
      fence = fence ? '' : marker
      return line
    }
    if (fence || HEADING.test(line)) return line
    return line.replace(TAGS, (tags) => {
      const mark = marks[n++]
      return mark ? `${tags}[=${mark}]` : tags
    })
  })
  return n === marks.length ? lines.join('\n') : answer
}

function CitationButton({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button
      type="button"
      title="Show the code"
      className="cursor-pointer text-left text-link [overflow-wrap:anywhere] hover:underline"
      onClick={onClick}
    >
      {children}
    </button>
  )
}

// Turns origin tags in text nodes into badges and code citations into buttons, through nested
// elements (emphasis, links).
function badgify(children: ReactNode, onCitation: (citation: string) => void): ReactNode {
  return Children.map(children, (child) => {
    if (typeof child === 'string') {
      const parts: ReactNode[] = []
      let last = 0
      for (const match of child.matchAll(TAG_OR_CITATION)) {
        const start = match.index ?? 0
        const verdict = match[2] as keyof typeof VERDICT | undefined
        const citation = match[3]
        const before = child.slice(last, start)
        parts.push(citation ? before : before.replace(/ $/, ''))
        if (citation) {
          parts.push(
            <CitationButton key={start} onClick={() => onCitation(citation)}>
              {citation}
            </CitationButton>,
          )
        } else if (verdict) {
          const { label, Icon } = VERDICT[verdict]
          parts.push(
            <span key={start} className={`verdict verdict-${verdict}`} title={label}>
              <Icon aria-hidden />
              <span className="sr-only">{verdict}</span>
            </span>,
          )
        } else {
          parts.push(
            <span key={start} className={`badge badge-${match[1]}`} title="origin of this sentence">
              {match[1]}
            </span>,
          )
        }
        last = start + match[0].length
      }
      if (last === 0) return child
      parts.push(child.slice(last))
      return parts
    }
    if (isValidElement<{ children?: ReactNode }>(child) && child.props.children !== undefined) {
      return cloneElement(child, undefined, badgify(child.props.children, onCitation))
    }
    return child
  })
}

// Answers are LLM output: react-markdown renders no raw HTML, so keep rehype-raw out.
export default function Answer({ result }: { result: QueryResult }) {
  const view = result.verification
  const [cited, setCited] = useState<{ citation: string; target?: string } | null>(null)
  const openSource = (s: Source) => setCited({ citation: s.citation, target: s.target })
  // The API ends every citation in its sources as start-end, also for one line.
  const openCitation = (citation: string) => {
    const full = citation.replace(/:(\d+)@/, ':$1-$1@')
    setCited({ citation, target: result.sources.find((s) => s.citation === full)?.target })
  }
  const answer = view ? withMarks(result.answer, view.marks) : result.answer
  return (
    <div className="mt-8">
      {!result.found && (
        <Alert variant="warning" className="mb-4">
          <Info />
          <AlertDescription>The indexed documents do not answer this question.</AlertDescription>
        </Alert>
      )}
      {/* The answer's own headings sit below this one, whatever level the model wrote. */}
      <h2 className="sr-only">Answer</h2>
      <div className="markdown">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            p: ({ children }) => <p>{badgify(children, openCitation)}</p>,
            li: ({ children }) => <li>{badgify(children, openCitation)}</li>,
            h1: ({ children }) => <h3>{children}</h3>,
            h2: ({ children }) => <h3>{children}</h3>,
            h3: ({ children }) => <h3>{children}</h3>,
            h4: ({ children }) => <h4>{children}</h4>,
            h5: ({ children }) => <h4>{children}</h4>,
            h6: ({ children }) => <h4>{children}</h4>,
          }}
        >
          {answer}
        </ReactMarkdown>
      </div>
      {view && (
        <p className="mt-3 mb-0 text-[13px] text-muted-foreground">
          Verified {view.verified} of {view.checked} cited sentences
          {view.unsupported > 0 && ` · ${view.unsupported} without a source`}
        </p>
      )}
      {result.sources.length > 0 && (
        <>
          <h3 className="mt-6 mb-2 font-semibold tracking-[-0.3px]">Sources</h3>
          <ul className="max-w-[72ch] divide-y border-t text-sm">
            {result.sources.map((source) => (
              <li key={source.ref} title={source.citation} className="py-2">
                {source.origin === 'code' ? (
                  <CitationButton onClick={() => openSource(source)}>
                    [{source.ref}] {sourceLabel(source)}
                  </CitationButton>
                ) : (
                  <>
                    [{source.ref}] {sourceLabel(source)}
                  </>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      <CitedCodePanel cited={cited} onClose={() => setCited(null)} />
    </div>
  )
}
