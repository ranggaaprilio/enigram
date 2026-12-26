import { useEffect, useState } from 'react'
import { getReadiness, type Readiness } from './api'

const AGAIN_MS = 5000 // while something is indexed and nothing can be answered yet

// What the workspace can answer yet, for its first steps: null until known, and when the API
// cannot say. Asked only while `wanted`.
export function useReadiness(wanted: boolean): Readiness | null {
  const [found, setFound] = useState<Readiness | null>(null)
  useEffect(() => {
    if (!wanted) return
    let timer: ReturnType<typeof setTimeout> | undefined
    let current = true
    const load = () =>
      getReadiness().then(
        (r) => {
          if (!current) return
          setFound(r)
          if (!r.ready && r.indexing > 0) timer = setTimeout(load, AGAIN_MS)
        },
        () => {}, // the page works without it
      )
    void load()
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [wanted])
  return found
}
