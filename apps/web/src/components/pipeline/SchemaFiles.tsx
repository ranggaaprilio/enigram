import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Database, Trash2, Upload } from 'lucide-react'
import { deleteSchema, listSchema, messageOf, uploadSchema, type Job } from '@/api'
import ErrorAlert from '@/components/ErrorAlert'
import { Button } from '@/components/ui/button'

const muted = 'm-0 text-[13px] text-muted-foreground'

// The workspace's database schema files (plans/workspace-ddl.md): one database shared by several
// repositories, or a schema no repository holds. Every repository's code index reads them with
// its own .sql files; uploading or deleting one queues an index of every repository.
export default function SchemaFiles(props: { canEdit: boolean; onJobs: (jobs: Job[]) => void }) {
  const { canEdit, onJobs } = props
  const [files, setFiles] = useState<string[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState<string | null>(null) // a delete re-indexes all

  const load = useCallback(async () => {
    try {
      setFiles((await listSchema()).files)
      setError(null)
    } catch (e) {
      setError(messageOf(e))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function change(action: () => Promise<{ jobs: Job[] }>, done: string) {
    setBusy(true)
    try {
      const { jobs } = await action()
      onJobs(jobs)
      toast.success(jobs.length ? `${done}; ${jobs.length} repositories queued for indexing` : done)
      setError(null)
    } catch (e) {
      setError(messageOf(e))
    } finally {
      setBusy(false)
      await load()
    }
  }

  async function onPick(e: React.ChangeEvent<HTMLInputElement>) {
    const picked = [...(e.target.files ?? [])]
    e.target.value = '' // the same file again fires a change
    for (const file of picked) await change(() => uploadSchema(file), `${file.name} uploaded`)
  }

  return (
    <section aria-labelledby="schema-heading" className="mt-10 flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <h2 id="schema-heading" className="m-0">
          Database schema
        </h2>
        {canEdit && (
          <Button asChild variant="outline" size="sm" className="ml-auto" disabled={busy}>
            <label>
              <Upload /> Upload .sql
              <input
                type="file"
                multiple
                accept=".sql"
                className="sr-only"
                disabled={busy}
                onChange={(e) => void onPick(e)}
              />
            </label>
          </Button>
        )}
      </div>
      <p className={muted}>
        SQL files with the tables of a database this workspace's repositories share, or one no
        repository holds (a <code>pg_dump --schema-only</code>, or the migrations joined in order).
        Every repository reads them after its own .sql files; a change indexes every repository
        again.
      </p>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      {files && files.length === 0 && <p className={muted}>No schema files.</p>}
      {files && files.length > 0 && (
        <ul
          aria-label="Schema files"
          className="m-0 list-none overflow-hidden rounded-lg border p-0"
        >
          {files.map((name) => (
            <li key={name} className="flex items-center gap-3 border-b px-4 py-2.5 last:border-b-0">
              <Database aria-hidden className="size-4 text-muted-foreground" />
              <span className="font-mono text-[13px]">{name}</span>
              {canEdit && confirming === name ? (
                <span className="ml-auto flex items-center gap-2 text-[13px]">
                  Delete and index every repository again?
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    disabled={busy}
                    onClick={() => {
                      setConfirming(null)
                      void change(() => deleteSchema(name), `${name} deleted`)
                    }}
                  >
                    Delete
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setConfirming(null)}
                  >
                    Cancel
                  </Button>
                </span>
              ) : (
                canEdit && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="ml-auto"
                    aria-label={`Delete ${name}`}
                    disabled={busy}
                    onClick={() => setConfirming(name)}
                  >
                    <Trash2 />
                  </Button>
                )
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
