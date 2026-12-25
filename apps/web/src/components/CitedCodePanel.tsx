import { useEffect, useRef, useState } from 'react'
import type * as Prism from 'prism-react-renderer'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { cn } from '@/lib/utils'
import { getCitedCode, type CitedCode } from '../api'
import { WsLink } from '../workspace'
import ErrorAlert from './ErrorAlert'
import Loading from './Loading'

// The page's own colours, so the code follows light and dark.
const THEME: Prism.PrismTheme = {
  plain: {},
  styles: [
    { types: ['comment'], style: { color: 'var(--muted-foreground)' } },
    { types: ['keyword', 'boolean', 'tag'], style: { color: 'var(--link)' } },
    { types: ['string', 'template-string', 'attr-value'], style: { color: 'var(--success)' } },
    { types: ['number', 'function', 'class-name'], style: { color: 'var(--info)' } },
  ],
}

// SQL is not in the library's bundle: it stays plain.
function language(file: string): string {
  if (/\.[mc]?tsx?$/.test(file)) return 'tsx'
  if (/\.[mc]?jsx?$/.test(file)) return 'jsx'
  if (file.endsWith('.json')) return 'json'
  return file.endsWith('.md') ? 'markdown' : 'plain'
}

// The code behind a citation of an answer, beside the answer.
export default function CitedCodePanel(props: {
  cited: { citation: string; target?: string } | null
  onClose: () => void
}) {
  const { cited } = props
  return (
    <Sheet open={cited !== null} onOpenChange={(open) => !open && props.onClose()}>
      <SheetContent className="w-full sm:max-w-3xl">
        {cited && <Panel key={cited.citation} {...cited} />}
      </SheetContent>
    </Sheet>
  )
}

function Panel({ citation, target }: { citation: string; target?: string }) {
  const [code, setCode] = useState<CitedCode | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    getCitedCode(citation)
      .then(setCode)
      .catch((e: Error) => setError(e.message))
  }, [citation])

  const colon = target?.indexOf(':') ?? -1 // "<repo id>:<symbol id>"
  const last = code?.lines.at(-1)?.n ?? 0
  return (
    <>
      <SheetHeader className="pr-10">
        <SheetTitle className="[overflow-wrap:anywhere]">{citation.split('@')[0]}</SheetTitle>
        <SheetDescription>
          {code && `${code.repo} at commit ${code.sha.slice(0, 12)}`}
        </SheetDescription>
        {target && colon > 0 && (
          <WsLink
            className="text-sm"
            to={`/knowledge?repo=${target.slice(0, colon)}&symbol=${encodeURIComponent(target.slice(colon + 1))}`}
          >
            Open in Knowledge
          </WsLink>
        )}
      </SheetHeader>
      {/* Only the code scrolls: the title and Close stay in view. */}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        {error ? <ErrorAlert>{error}</ErrorAlert> : code ? <Lines code={code} /> : <Loading />}
        {code && last < code.end && (
          <p className="mt-2 mb-0 text-[13px] text-muted-foreground">
            Shown up to line {last}; the citation ends at line {code.end}.
          </p>
        )}
      </div>
    </>
  )
}

function Lines({ code }: { code: CitedCode }) {
  // Loaded with the first panel. The code is readable before it arrives, and without it.
  const [prism, setPrism] = useState<typeof Prism | null>(null)
  useEffect(() => {
    import('prism-react-renderer').then(setPrism).catch(() => {})
  }, [])
  const first = useRef<HTMLDivElement>(null)
  useEffect(() => {
    first.current?.scrollIntoView?.({ block: 'center' })
  }, [])

  const row = (i: number, text: React.ReactNode) => {
    const { n } = code.lines[i]
    const cited = n >= code.start && n <= code.end
    return (
      <div
        key={n}
        ref={n === code.start ? first : undefined}
        data-cited={cited || undefined}
        className={cn('flex border-l-2 border-transparent', cited && 'border-info bg-info-bg')}
      >
        <span className="w-12 shrink-0 pr-3 text-right text-muted-foreground select-none">{n}</span>
        <span className="min-w-0 whitespace-pre-wrap [overflow-wrap:anywhere]">{text}</span>
      </div>
    )
  }
  return (
    <pre className="m-0 rounded-md bg-card py-3 text-[13px] leading-relaxed">
      {prism ? (
        <prism.Highlight
          theme={THEME}
          code={code.lines.map((l) => l.text).join('\n')}
          language={language(code.file)}
        >
          {({ tokens, getTokenProps }) => (
            <>
              {tokens.map((line, i) =>
                row(
                  i,
                  line.map((token, k) => <span key={k} {...getTokenProps({ token })} />),
                ),
              )}
            </>
          )}
        </prism.Highlight>
      ) : (
        code.lines.map((l, i) => row(i, l.text))
      )}
    </pre>
  )
}
