import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { useAccess } from './access'
import { getJob, listActiveJobs, type Job } from './api'
import { useWorkspacePath } from './workspace'

const LOOK_MS = 5000 // only while a job is followed

// What a finished job is called: [done, failed]; null says nothing. Other kinds (graph edits,
// conflict detection) report on their own page.
const OUTCOME: Record<string, [string | null, string]> = {
  index: ['is indexed', 'could not be indexed'],
  index_repo: ['is indexed', 'could not be indexed'],
  delete_document: [null, 'could not be deleted'],
  delete_repo: [null, 'could not be deleted'],
}
// Indexes nobody asked for: they end quietly unless they fail.
const AUTOMATIC = ['poll', 'webhook']

const isActive = (job: Job) => job.status === 'queued' || job.status === 'running'

function subject({ payload }: Job): string {
  if (typeof payload.book === 'string') return payload.book
  if (typeof payload.url !== 'string') return 'The repository'
  const name = payload.url.replace(/^https:\/\/[^/]+\//, '')
  return payload.snapshot ? `The snapshot of ${name}` : name
}

interface JobWatch {
  follow: (job: Job) => void // a job this page just queued
  report: (active: Job[]) => void // what a page that asks GET /jobs itself got
}

const Watch = createContext<JobWatch>({ follow: () => {}, report: () => {} })

export const useJobWatch = () => useContext(Watch)

// Says on any page when an index job ends (plans/improve-2-onboarding-feedback.md, 2.4). It looks
// at GET /jobs once per page, then again only while something runs. `page`: the open page's
// path segment; Pipeline asks by itself and reports here.
export function JobWatchProvider({ page, children }: { page: string; children: ReactNode }) {
  const maintains = useAccess().can('maintainer')
  const navigate = useNavigate()
  const path = useWorkspacePath()
  const followed = useRef(new Map<number, Job>())
  const [looks, setLooks] = useState(0) // bumped after every look, so the next one is planned
  const here = useRef({ page, maintains, open: () => {} })
  here.current = { page, maintains, open: () => void navigate(path('/pipeline')) }

  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const announce = useCallback((job: Job) => {
    const said = OUTCOME[job.kind]
    if (!said) return
    const automatic = AUTOMATIC.includes(String(job.payload.trigger))
    const { page, maintains, open } = here.current
    const action = page === 'pipeline' ? undefined : { label: 'Open Pipeline', onClick: open }
    if (job.status === 'done') {
      if (said[0] && !automatic) toast.success(`${subject(job)} ${said[0]}`, { action })
    } else if (maintains || !automatic) {
      const description = job.fix ?? job.error ?? undefined
      toast.error(`${subject(job)} ${said[1]}`, { description, action, duration: 10_000 })
    }
  }, [])

  const report = useCallback(
    async (active: Job[]) => {
      for (const job of active) if (OUTCOME[job.kind]) followed.current.set(job.id, job)
      const ids = new Set(active.map((j) => j.id))
      const gone = [...followed.current.keys()].filter((id) => !ids.has(id))
      for (const id of gone) followed.current.delete(id)
      const ended = await Promise.all(gone.map((id) => getJob(id).catch(() => null)))
      if (!alive.current) return
      for (const job of ended) {
        if (!job) continue
        // Queued after `active` was read.
        if (isActive(job)) followed.current.set(job.id, job)
        else announce(job)
      }
      setLooks((n) => n + 1)
    },
    [announce],
  )

  const look = useCallback(
    () =>
      listActiveJobs()
        .then(report)
        .catch(() => setLooks((n) => n + 1)), // tried again while a job is followed
    [report],
  )

  useEffect(() => {
    if (page !== 'pipeline') void look()
  }, [page, look])

  useEffect(() => {
    if (page === 'pipeline' || followed.current.size === 0) return
    const timer = setTimeout(() => void look(), LOOK_MS)
    return () => clearTimeout(timer)
  }, [looks, page, look])

  const follow = useCallback((job: Job) => {
    followed.current.set(job.id, job)
    setLooks((n) => n + 1)
  }, [])
  const [watch] = useState<JobWatch>(() => ({ follow, report: (active) => void report(active) }))

  return <Watch.Provider value={watch}>{children}</Watch.Provider>
}
