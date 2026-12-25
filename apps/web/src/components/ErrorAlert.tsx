import { createContext, useContext } from 'react'
import { CircleAlert } from 'lucide-react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

// Opens the current page anew, so it loads its data again; set by the page shell.
export const RetryPage = createContext<(() => void) | null>(null)

// `error-box` marks the message itself, so callers and tests can find it by its text.
// `retry`: true offers to open the page anew, for a page whose data did not load (what was typed
// or shown only once on it is lost); a function is called instead.
export default function ErrorAlert({
  children,
  retry = false,
}: {
  children: string
  retry?: boolean | (() => void)
}) {
  const page = useContext(RetryPage)
  const again = typeof retry === 'function' ? retry : retry ? page : null
  return (
    <Alert variant="destructive" className="my-4">
      <CircleAlert />
      <AlertDescription>
        <span className="error-box">{children}</span>
        {again && (
          <Button type="button" size="sm" variant="secondary" className="mt-2" onClick={again}>
            Retry
          </Button>
        )}
      </AlertDescription>
    </Alert>
  )
}
