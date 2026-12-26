// Typed client for the FastAPI service. Every path goes through /api: the Vite proxy in dev,
// nginx in the container.

export type DocStatus =
  | 'queued'
  | 'running'
  | 'parsed'
  | 'indexed'
  | 'failed'
  | 'done'
  | 'deleting'
  | 'budget_exceeded' // a worker job stopped by MAX_TOKENS_PER_JOB or DAILY_TOKEN_BUDGET

export interface Job {
  id: number
  kind: string
  payload: Record<string, unknown>
  status: DocStatus
  result: Record<string, unknown> | null
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  progress?: JobProgress | null // a running repository job's stage (Pipeline page)
  attempts?: number // how often it was started
  fix?: string | null // failed: what to do about it
  run_after?: string | null // queued again after a failure (`error`): not before this
}

// The stage a repository job is in; from the scan on, `detail.stages` lists every stage of the run.
export type JobStage = 'clone' | 'scan' | 'code' | 'docs'

export interface JobProgress {
  stage: JobStage
  detail: { stages?: JobStage[]; markdown?: number; code?: string | null }
  at: string
}

export interface DocumentRow {
  book: string
  file: string | null
  title: string | null
  status: DocStatus | null
  pages: number | null
  chunks: number | null
  error: string | null
  updated_at: string | null
  repo: string | null // the Git repository it was indexed from
  job: Job | null
}

export interface UploadResult {
  book: string
  status: DocStatus
  job: Job | null
}

export interface Source {
  ref: number
  title: string
  section: string // "-" when the chunk had no heading, "" when the citation was truncated
  pages: string
  citation: string
  origin?: string // code | summary | human | document; absent on answers before Phase 2
  target?: string // "<repo id>:<symbol id>" for a code source, the note id for a human one
}

export interface ContextChunk {
  ref: number
  chunk_id: string
  text: string
}

export interface ContextEntity {
  name: string
  type: string
  description: string
}

export interface ContextRelation {
  source: string
  target: string
  keywords: string
  description: string
}

export type Mode = 'mix' | 'naive'

// One tool call of the answering agent, in order (agent_loop.py): what it searched or read, and
// how many characters came back.
export interface AgentStep {
  tool: string
  args: Record<string, unknown>
  chars: number
}

// Seconds of the whole answer and of each stage, null for a stage that called no model
// (application/timings.py). `final_turn` is the last model call of `loop`.
export interface Timings {
  total: number
  rewrite: number | null
  route: number | null
  documents: number | null
  loop: number | null
  repair?: number | null // absent in older answers
  guard: number | null
  verify: number | null
  final_turn: number | null
  tool_turns: number | null
}

export interface QueryResult {
  question: string
  answer: string
  sources: Source[]
  chunks: ContextChunk[]
  entities: ContextEntity[]
  relations: ContextRelation[]
  found: boolean
  query_secs: number
  // 'auto': the router merged a code answer and a documents answer.
  mode: Mode | 'enigram-agent' | 'auto'
  extra?: { route?: RouteDecision; trace?: AgentStep[]; timings?: Timings }
  verification?: VerificationView | null
}

// What of an answer's per-sentence verification may show (VERIFY_BADGES): one mark per tagged
// sentence in the answer's order (null: no mark), and the counts.
export interface VerificationView {
  marks: ('verified' | 'unverified' | null)[]
  verified: number
  checked: number
  unsupported: number
}

// The router's decision (application/routing.py), on answers from scope 'auto' or forced.
export interface RouteDecision {
  route: string
  targets: string[]
  method: string
  rules: string[]
  confidence: number | null
}

export type AnnotationStatus =
  | 'verified'
  | 'needs_verification'
  | 'orphaned'
  | 'proposed'
  | 'rejected'

export type TargetKind = 'symbol' | 'entity' | 'document'

export interface Candidate {
  id: string
  qualified_name: string
  file: string
}

export interface Annotation {
  id: number
  target_kind: TargetKind
  target_ref: string
  repo_id: number | null
  scope: 'deps' | 'body'
  text: string
  author: string
  by: string
  owner: string
  status: AnnotationStatus
  reason: string | null
  conflict: boolean
  target_hash: string | null
  deps_hash: string | null
  candidates: Candidate[]
  verified_by: string | null
  verified_at: string | null
  verify_by: string | null
  created_at: string
  updated_at: string
  via: 'api' | 'mcp' | 'git' // mcp: an agent's proposal; only another verifier key may approve it; git: from a commit message
  question: string | null // the question an MCP proposal answers
  memory_id: number | null // the agent memory it was promoted from
  note_type: NoteType
  // The summary the Code page showed when the note was written or last verified (symbol notes
  // only; null on older notes): kept for the re-check, as a re-index deletes old summaries.
  // The GET /annotations list leaves the text out.
  summary_kind: 'flow' | 'symbol' | null
  summary_text?: string | null
  // Why the decider marked the note as conflicting (the judge's words); null otherwise, when it
  // could not be written, and on conflicts found before it was kept.
  conflict_reason?: string | null
}

// What a note claims; old notes and agent proposals are technical.
export type NoteType = 'business_rule' | 'expected_behavior' | 'known_issue' | 'technical'

export const NOTE_TYPES: Record<NoteType, string> = {
  business_rule: 'Business rule',
  expected_behavior: 'Expected behavior',
  known_issue: 'Known issue',
  technical: 'Technical',
}

export interface AnnotationEvent {
  id: number
  annotation_id: number
  actor: string
  action: string
  old: Record<string, unknown> | null
  new: Record<string, unknown> | null
  at: string
}

export interface AnnotationWithEvents extends Annotation {
  events: AnnotationEvent[]
}

export interface NewAnnotation {
  target_kind: TargetKind
  target_ref: string
  text: string
  repo?: number
  by?: string
  scope?: 'deps' | 'body'
  owner?: string
  verify_by?: string
  note_type?: NoteType
  proposed?: boolean // stay a proposal even for the owner key (a Code-page claim about the code)
}

export interface AnnotationPatch {
  status?: 'verified' | 'rejected' | 'needs_verification'
  text?: string
  owner?: string
  verify_by?: string
  conflict?: boolean
  target_ref?: string
  by?: string
}

export interface RepoRow {
  id: number
  url: string
  ref: string | null
  name: string
  indexed_sha: string
  indexed_at: string | null
  webhook: boolean
}

// One entry point of a repository (code_browse.features_view); a symbol with two routes is two rows.
export interface Feature {
  symbol_id: string
  qualified_name: string
  kind: string // http_route, cron, ...
  route: string
  framework: string
  file: string
  line_start: number
  line_end: number
  notes: number // active notes on the symbol
  reviewed: boolean // a current "looks right" marker on its summary
}

export interface FeatureList {
  features: Feature[] // at most the first 500 (FEATURE_LIST_MAX)
  total: number
}

export interface SymbolStep {
  id: string
  qualified_name: string
  kind: string
  file: string
  line_start: number
  line_end: number
  summary: string | null
  notes: number
}

// GET /repos/{id}/symbols/{sid} (code_browse.symbol_view)
export interface SymbolView {
  symbol: {
    id: string
    qualified_name: string
    kind: string
    file: string
    line_start: number
    line_end: number
    parent: string | null
    signature: string | null
    exported: boolean
    decorators: string[]
    body: string
  }
  location: string // "src/a.ts:8-11@<sha12>"
  entrypoints: { kind: string; route: string; framework: string }[]
  summary: { flow: string | null; symbol: string | null }
  steps: SymbolStep[]
  external: string[]
  callers: SymbolRef[] // repository symbols that call this one directly
  notes: Annotation[]
  review: Review | null
}

export interface SymbolRef {
  id: string
  qualified_name: string
  kind: string
  file: string
  line_start: number
  line_end: number
  notes: number
}

// GET /repos/{id}/tree (code_browse.tree_view): every indexed file, its symbols in line order.
export interface TreeSymbol {
  id: string
  qualified_name: string
  kind: string
  line_start: number
  line_end: number
  parent: string | null
  notes: number
}

export interface TreeFile {
  path: string
  symbols: TreeSymbol[]
}

// A "looks right" marker on a symbol's summary; `current` is false once the summary changed.
export interface Review {
  by: string
  actor: string
  at: string
  current: boolean
}

export interface QuerySummary {
  id: number
  source: string
  question: string
  mode: Mode
  found: boolean | null
  query_secs: number | null
  error: string | null
  created_at: string
}

export interface QueryRecord extends QuerySummary {
  result: QueryResult | null
  verification?: VerificationView | null
}

export interface GraphEntity {
  name: string
  type: string | null
  description: string | null
  degree: number // how many relations it has
}

export interface GraphType {
  type: string
  count: number
}

export interface GraphRelation {
  source: string
  target: string
  keywords: string | null
  description: string | null
}

export interface GraphSearch {
  entities: GraphEntity[]
  relations: GraphRelation[]
}

// Graph edits run in the index worker: the API answers with the queued job.
export interface JobAccepted {
  job: Job
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// FastAPI: {"detail": "text"} for HTTPException, {"detail": [{"msg": ...}]} for validation.
// nginx error pages are HTML, so fall back to the status line.
function errorMessage(res: Response, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg
  return `${res.status} ${res.statusText}`.trim()
}

export interface Workspace {
  name: string
  created_at: string
}

// The workspace every request works on (X-Enigram-Workspace), set by the page shell from the
// URL; null sends none, which the API answers from its process workspace.
let workspace: string | null = null

export function setWorkspace(name: string | null) {
  workspace = name
}

// Told when the API answers 401 to any call: the session ended, or there is none.
let signedOut: (() => void) | null = null

export function onSignedOut(handler: (() => void) | null) {
  signedOut = handler
}

function failed(res: Response, body: unknown): ApiError {
  if (res.status === 401) signedOut?.()
  return new ApiError(res.status, errorMessage(res, body))
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, withHeaders(init, workspace))
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) throw failed(res, body)
  return body as T
}

function withHeaders(init: RequestInit | undefined, name: string | null): RequestInit {
  const headers = new Headers(init?.headers)
  if (name) headers.set('X-Enigram-Workspace', name)
  // A signed-in user's writes ride on the session cookie; the API wants this header on them,
  // which a cross-site form cannot send (R4).
  headers.set('X-Requested-With', 'enigram')
  return { ...init, headers }
}

export const getHealth = () => request<{ status: string; workspace: string }>('/health')

export const listDocuments = () => request<DocumentRow[]>('/documents')

export function uploadDocument(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<UploadResult>('/documents', { method: 'POST', body: form })
}

// The workspace's schema .sql files (plans/workspace-ddl.md): every repository's code index reads
// them; a change queues an index of every repository (`jobs`).
export const listSchema = () => request<{ files: string[] }>('/schema')

export function uploadSchema(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<{ name: string; sha256: string; jobs: Job[] }>('/schema', {
    method: 'POST',
    body: form,
  })
}

export const deleteSchema = (name: string) =>
  request<{ name: string; jobs: Job[] }>(`/schema/${encodeURIComponent(name)}`, {
    method: 'DELETE',
  })

export const getJob = (id: number) => request<Job>(`/jobs/${id}`)
// The queued and running jobs, oldest first.
export const listActiveJobs = () => request<Job[]>('/jobs')

// A worker job: the document stays listed as `deleting` until it is gone.
export const deleteDocument = (book: string) =>
  request<UploadResult>(`/documents/${encodeURIComponent(book)}`, { method: 'DELETE' })

const sendJson = <T>(path: string, body: unknown) =>
  request<T>(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })

export const listWorkspaces = () => request<Workspace[]>('/workspaces')

// GET /me: the caller and its role per workspace; principal null when the API has no keys.
export interface Me {
  principal: {
    name: string
    kind: string // key | user (signed in with the login provider)
    owner: boolean
    default_workspace: string | null
    display_name?: string | null
  } | null
  roles: Record<string, string>
}

export const getMe = () => request<Me>('/me')

// Whether the API can sign people in (OIDC is set); login itself is a page redirect.
export const getAuthConfig = () => request<{ login: boolean }>('/auth/config')

export const logout = () => request<null>('/auth/logout', { method: 'POST' })

export const loginUrl = (next: string) => `/api/auth/login?next=${encodeURIComponent(next)}`

// Members and keys of the current workspace (plans/rbac.md): its admins only.
export type Role = 'viewer' | 'contributor' | 'maintainer' | 'admin'

export interface Member {
  name: string
  kind: string // 'user' (a person, by email) or 'key'
  role: Role
  owner: boolean
  display_name?: string | null
  signed_in?: boolean // a user: false while invited and not yet signed in
}

export const listMembers = () => request<Member[]>('/members')

// A person by email, before or after they first sign in (needs OIDC).
export const inviteMember = (email: string, role: Role) =>
  sendJson<{ name: string; role: Role }>('/members', { email, role })

export const setMember = (name: string, role: Role) =>
  request<{ name: string; role: Role }>(`/members/${encodeURIComponent(name)}`, {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ role }),
  })

export const removeMember = (name: string) =>
  request<null>(`/members/${encodeURIComponent(name)}`, { method: 'DELETE' })

// The key is in this answer only: the API keeps its hash.
export const createKey = (name: string, role: Role) =>
  sendJson<{ name: string; role: Role; key: string }>('/keys', { name, role })

export const revokeKey = (name: string) =>
  request<null>(`/keys/${encodeURIComponent(name)}`, { method: 'DELETE' })

export const createWorkspace = (name: string) => sendJson<Workspace>('/workspaces', { name })

export const listQueries = (limit = 50) => request<QuerySummary[]>(`/queries?limit=${limit}`)

export const getQuery = (id: number) => request<QueryRecord>(`/queries/${id}`)

// No phrase lists the whole graph, most connected entities first; `type` narrows entities only.
export function searchGraph(params: {
  q?: string
  type?: string
  offset?: number
  limit?: number
}) {
  const query = new URLSearchParams()
  if (params.q) query.set('q', params.q)
  if (params.type) query.set('type', params.type)
  query.set('limit', String(params.limit ?? 50))
  query.set('offset', String(params.offset ?? 0))
  return request<GraphSearch>(`/graph/search?${query}`)
}

export const graphTypes = () => request<GraphType[]>('/graph/types')

export const entityRelations = (name: string) =>
  request<GraphRelation[]>(`/graph/relations?entity=${encodeURIComponent(name)}`)

export const editEntity = (body: { name: string; description?: string; entity_type?: string }) =>
  sendJson<JobAccepted>('/graph/entity/edit', body)

export const editRelation = (body: {
  source: string
  target: string
  description?: string
  keywords?: string
}) => sendJson<JobAccepted>('/graph/relation/edit', body)

export const mergeEntities = (body: { sources: string[]; target: string; description?: string }) =>
  sendJson<JobAccepted>('/graph/entity/merge', body)

export const deleteEntity = (name: string) =>
  request<JobAccepted>(`/graph/entity/${encodeURIComponent(name)}`, { method: 'DELETE' })

export const deleteRelation = (source: string, target: string) =>
  request<JobAccepted>(
    `/graph/relation?source=${encodeURIComponent(source)}&target=${encodeURIComponent(target)}`,
    { method: 'DELETE' },
  )

// `token`: a private repository's access token; the API stores it encrypted, never in the job.
export const indexRepo = (url: string, ref?: string, token?: string) =>
  sendJson<{ repo: string; job: Job }>('/repos', {
    url,
    ...(ref ? { ref } : {}),
    ...(token ? { token } : {}),
  })

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function listAnnotations(params: {
  status?: string
  target_kind?: string
  repo?: number
  target_ref?: string
}) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return request<Annotation[]>(`/annotations${qs ? `?${qs}` : ''}`)
}

export const createAnnotation = (body: NewAnnotation) => sendJson<Annotation>('/annotations', body)

// GET /review: notes waiting for a person (plan item 5, A2), with their context.
export type ReviewReason = 'proposed' | 'needs_verification' | 'orphaned' | 'conflict'

export interface ReviewItem {
  reason: ReviewReason
  note: Annotation
  repo_name: string | null
  summary_then: string | null // the summary the note was written against
  summary_now: string | null
  summary_now_kind: 'flow' | 'symbol' | null
}

export const getReview = () => request<ReviewItem[]>('/review')

// GET /targets: what a note can be about, found by what people know (plan item 5, A1).
export interface Target {
  kind: 'feature' | 'symbol' | 'entity' | 'document' // how the form groups it
  target_kind: TargetKind
  target_ref: string
  repo: number | null
  repo_name: string | null
  label: string
  detail: string
  summary: string | null
}

export const searchTargets = (q: string) => request<Target[]>(`/targets?q=${encodeURIComponent(q)}`)

export const getAnnotation = (id: number) => request<AnnotationWithEvents>(`/annotations/${id}`)

export const patchAnnotation = (id: number, body: AnnotationPatch) =>
  request<Annotation>(`/annotations/${id}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })

export const deleteAnnotation = (id: number) =>
  request<null>(`/annotations/${id}`, { method: 'DELETE' })

// The glossary (plans/ontology-features.md, feature 3): business terms, their synonyms and where
// they live. Drafts (`enigram terms draft`) and contributors' terms are `proposed`; a maintainer
// verifies, rejects, edits a checked term or deletes one.
export type TermStatus = 'proposed' | 'verified' | 'rejected'

export interface TermLink {
  kind: 'symbol' | 'document'
  ref: string // a symbol id (file#qualified_name) or a document name
  repo_id: number | null
  method: 'human' | 'name_match' | 'llm_pick'
}

export interface Term {
  id: number
  name: string
  description: string
  synonyms: string[]
  status: TermStatus
  generation_status: 'ok' | 'fallback'
  links: TermLink[]
  author: string
  verified_by: string | null
  verified_at: string | null
  created_at: string
  updated_at: string
}

export interface TermPatch {
  name?: string
  description?: string
  synonyms?: string[]
  status?: TermStatus
}

export function listTerms(params: { q?: string; status?: TermStatus }) {
  const query = new URLSearchParams()
  if (params.q) query.set('q', params.q)
  if (params.status) query.set('status', params.status)
  const qs = query.toString()
  return request<Term[]>(`/terms${qs ? `?${qs}` : ''}`)
}

export const createTerm = (body: { name: string; description: string; synonyms: string[] }) =>
  sendJson<Term>('/terms', body)

export const patchTerm = (id: number, body: TermPatch) =>
  request<Term>(`/terms/${id}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })

export const deleteTerm = (id: number) => request<null>(`/terms/${id}`, { method: 'DELETE' })

export const listRepos = () => request<RepoRow[]>('/repos')

// A new webhook secret, in this answer only; the previous one stops working (admins only).
export const rotateWebhookSecret = (repoId: number) =>
  request<{ secret: string }>(`/repos/${repoId}/secret`, { method: 'POST' })

// GET /setup: what the API's .env sets, one row per variable; a secret has no value, only `set`.
export interface SetupRow {
  group: string
  label: string
  env: string
  value: string | null
  set: boolean
  secret: boolean
}

export const getSetup = () => request<{ workspace: string; settings: SetupRow[] }>('/setup')

export const listFeatures = (repoId: number, q = '') =>
  request<FeatureList>(`/repos/${repoId}/features${q ? `?q=${encodeURIComponent(q)}` : ''}`)

export const getTree = (repoId: number) => request<{ files: TreeFile[] }>(`/repos/${repoId}/tree`)

// Symbol ids are "<file>#<qualified_name>": encode them as one path segment (%2F, %23).
export const getSymbol = (repoId: number, symbolId: string) =>
  request<SymbolView>(`/repos/${repoId}/symbols/${encodeURIComponent(symbolId)}`)

// GET /code (code_agent.cited_code): the lines a code citation points at and those around them.
export interface CitedCode {
  repo: string
  file: string
  start: number
  end: number
  sha: string
  lines: { n: number; text: string }[]
}

export const getCitedCode = (citation: string) =>
  request<CitedCode>(`/code?citation=${encodeURIComponent(citation)}`)

export const reviewSymbol = (repoId: number, symbolId: string, by: string) =>
  sendJson<Review>(`/repos/${repoId}/symbols/${encodeURIComponent(symbolId)}/review`, { by })

export const unreviewSymbol = (repoId: number, symbolId: string) =>
  request<null>(`/repos/${repoId}/symbols/${encodeURIComponent(symbolId)}/review`, {
    method: 'DELETE',
  })

export const deleteRepo = (id: number) =>
  request<{ repo: number; job: Job }>(`/repos/${id}`, { method: 'DELETE' })

// GET /stats: the Dashboard's numbers (plan item 6, D1). Days are UTC days ("2026-11-08"); the
// daily series hold only days with data.
export interface Stats {
  workspace: string
  days: number
  since: string
  tokens: {
    budget: number | null // null: unlimited
    per_key_budget: number | null
    today: number
    left_today: number | null
    by_day: { day: string; source: string; tokens: number }[]
    by_key: { day: string; api_key: string; tokens: number }[] | null // admin only
  }
  questions: {
    asked: number
    unanswered: number
    errors: number
    p50_secs: number | null
    p95_secs: number | null
    by_day: { day: string; asked: number; unanswered: number; errors: number }[]
  }
  answers: {
    routes: { targets: string; method: string; count: number }[]
    origins: Partial<Record<'code' | 'summary' | 'human' | 'document' | 'unsupported', number>>
  }
  knowledge: {
    documents: Record<string, number>
    repos: {
      id: number
      name: string
      url: string
      ref: string | null
      indexed_sha: string
      indexed_at: string
      files: number
      symbols: number
      entrypoints: number
    }[]
  }
  review: {
    entrypoints: { entrypoints: number; reviewed: number; current: number }
    notes: { note_type: NoteType; status: string; count: number }[]
  }
  attention: {
    proposed: number
    needs_verification: number
    orphaned: number
    note_conflicts: number
    doc_conflicts: number
    failed_jobs: number
    budget_exceeded_jobs: number
    jobs_since_days: number
  }
}

export const getStats = (days: number) => request<Stats>(`/stats?days=${days}`)

// GET /readiness: whether the workspace can answer yet, and its first steps.
export interface Readiness {
  ready: boolean // something is indexed
  indexing: number // index jobs queued or running
  asked: boolean // a question was asked before
  examples: string[] // questions about its own routes, pages and documents
}

export const getReadiness = () => request<Readiness>('/readiness')

// GET /stats/weak-answers: answers that show where a note or a document is missing.
export type WeakReason = 'down' | 'unanswered' | 'unsupported' | 'partly'

export interface WeakAnswer {
  id: number // the query: its trace
  source: string
  question: string
  created_at: string
  found: boolean | null
  sentences: number
  unsupported: number // sentences without a source
  partly: number // sentences their source backs only partly; 0 without VERIFY_ANSWERS
  repos: string[] // the repositories the agent looked in
  target: string | null // "repo:symbol" of the first cited symbol
  down: number // readers
  comments: string[]
  reasons: WeakReason[]
}

export interface WeakAnswers {
  days: number
  since: string
  truncated: boolean
  items: WeakAnswer[]
}

export const getWeakAnswers = (days: number) =>
  request<WeakAnswers>(`/stats/weak-answers?days=${days}`)

// GET /stats/repos and /stats/repos/{id} (plan item 6, D2b).
export type RemoteStatus = 'current' | 'behind' | 'unreachable' | 'unchecked'

export interface IndexRun {
  job_id: number
  status: string // queued | running | done | failed | budget_exceeded
  trigger: string | null // manual | poll | webhook | schema
  created_at: string
  finished_at: string | null
  secs: number | null
  commit_sha: string | null
  commit_at: string | null
  tokens: number | null
  files_changed: number | null
  symbols_changed: number | null
  staleness: Record<string, number> | null
  error: string | null
  fix?: string | null // failed: what to do about it
}

export interface RepoStat {
  id: number
  name: string
  url: string
  ref: string | null
  indexed_sha: string
  commit_at: string | null // the indexed commit's date; null when no job recorded it
  indexed_at: string
  remote: {
    status: RemoteStatus
    sha: string | null
    checked_at: string | null
    error: string | null
  }
  updates: 'webhook' | 'poll' | 'manual'
  last_run: IndexRun | null
  files: number
  symbols: number
  entrypoints: number
  documents: number
}

export interface RepoStatDetail extends RepoStat {
  runs: IndexRun[]
  quality: {
    adapters: Record<string, number> | null
    fallback: string | null
    unmatched_frameworks: string[] | null
    files_skipped: Record<string, number> | null
    calls_resolved_share: number | null
    calls_in_repo_share: number | null
    diagnostics_sample: string[] | null
    secrets_redacted: number | null
  }
  summaries: Record<string, number> | null
  staleness: Record<string, number> | null
}

export const getRepoStats = () => request<RepoStat[]>('/stats/repos')
export const getRepoStat = (id: number) => request<RepoStatDetail>(`/stats/repos/${id}`)

// GET /stats/workspaces: every workspace against the daily budget, for an owner (plan item 6, D3).
export interface WorkspaceStatRow {
  workspace: string
  tokens_today: number
  left_today: number | null
  tokens_period: number
  asked: number
  unanswered: number
  waiting: number
  failed_jobs: number
}

export interface WorkspaceStats {
  days: number
  since: string
  budget: number | null // each workspace's daily cap; null: unlimited
  jobs_since_days: number
  workspaces: WorkspaceStatRow[]
  total: Omit<WorkspaceStatRow, 'workspace' | 'left_today'>
}

export const getWorkspaceStats = (days: number) =>
  request<WorkspaceStats>(`/stats/workspaces?days=${days}`)

// GET/DELETE /memories, POST /memories/{id}/note (plan item 7, M1): agent memories for people.
// A maintainer sees every key's; anyone else only their own.
export interface MemoryRow {
  id: number
  text: string
  created_at: string
  api_key: string | null // the key that saved it; null without ENIGRAM_API_KEYS
  embed_model: string | null
  stale_model: boolean // embedded with an older model: never found by meaning
  score?: number // mode=semantic only: 1 = same meaning
}

export interface MemoryDetail extends MemoryRow {
  notes: Annotation[] // made from it
}

export type MemoryMode = 'text' | 'semantic'

export const listMemories = (opts: { q?: string; mode?: MemoryMode; key?: string } = {}) => {
  const params = new URLSearchParams()
  if (opts.q) params.set('q', opts.q)
  if (opts.mode && opts.mode !== 'text') params.set('mode', opts.mode)
  if (opts.key) params.set('key', opts.key)
  const query = params.toString()
  return request<MemoryRow[]>(`/memories${query ? `?${query}` : ''}`)
}

export const getMemory = (id: number) => request<MemoryDetail>(`/memories/${id}`)

export const deleteMemory = (id: number) => request<null>(`/memories/${id}`, { method: 'DELETE' })

export const noteFromMemory = (
  id: number,
  body: Omit<NewAnnotation, 'owner' | 'verify_by' | 'proposed'>,
) => sendJson<Annotation>(`/memories/${id}/note`, body)

// Chat (plan item 8, C1). A session belongs to whoever started it; `shared` lets every member
// of the workspace read it. Each answer is a trace (`query_id`).
export interface ChatSession {
  id: number
  owner: string | null
  title: string
  agent: string
  shared: boolean
  created_at: string
  updated_at: string
  mine: boolean
}

export interface ChatMessage {
  id: number
  session_id: number
  role: 'user' | 'agent'
  agent: string | null
  text: string
  query_id: number | null
  tokens: number
  error: string | null // the answer failed (budget, provider): the text is empty
  created_at: string
  // An answer's, from its trace:
  sources?: Source[]
  found?: boolean | null
  verification?: VerificationView | null
  feedback?: Feedback | null // the caller's own
}

export interface Feedback {
  value: 'up' | 'down'
  comment: string
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[]
}

export interface ChatAgent {
  name: string // in the API and @mentions
  label: string
  description: string
  aliases: string[] // other @names
  custom?: boolean // an admin's (C4); then also the fields below
  route?: AgentRoute
  focus?: string
  note_types?: NoteType[]
  created_by?: string | null
  updated_at?: string
}

// Where a custom agent looks: the router picks code, documents or both; the code only; or one
// agent that searches the code, documents and team notes until it has the answer.
export type AgentRoute = 'auto' | 'code' | 'agent'

export interface AgentFields {
  label: string
  description: string
  route: AgentRoute
  focus: string
  note_types: NoteType[]
}

// The events of one turn (POST /chat/sessions/{id}/messages, server-sent events).
export type ChatEvent =
  // `answering`: one agent, or a panel's (C3), which answer at once.
  | { event: 'question'; data: ChatMessage & { title: string; answering: string[] } }
  | { event: 'step'; data: { tool: string; label: string; agent: string } }
  | { event: 'answer'; data: ChatMessage }
  | { event: 'error'; data: { detail: string } }

export const listChatSessions = () => request<ChatSession[]>('/chat/sessions')

export const listChatAgents = () => request<ChatAgent[]>('/chat/agents')

export const createChatSession = (agent?: string) =>
  sendJson<ChatSession>('/chat/sessions', agent ? { agent } : {})

export const getChatSession = (id: number) => request<ChatSessionDetail>(`/chat/sessions/${id}`)

export const updateChatSession = (
  id: number,
  body: { title?: string; shared?: boolean; agent?: string },
) =>
  request<ChatSession>(`/chat/sessions/${id}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })

// Ends the answer being written; false when this API process runs none for the session.
export const stopChatAnswer = (id: number) =>
  sendJson<{ stopped: boolean }>(`/chat/sessions/${id}/stop`, {})

const feedbackPath = (session: number, message: number) =>
  `/chat/sessions/${session}/messages/${message}/feedback`

export const setFeedback = (session: number, message: number, feedback: Feedback) =>
  request<null>(feedbackPath(session, message), {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(feedback),
  })

export const clearFeedback = (session: number, message: number) =>
  request<null>(feedbackPath(session, message), { method: 'DELETE' })

export const deleteChatSession = (id: number) =>
  request<null>(`/chat/sessions/${id}`, { method: 'DELETE' })

// C4: an admin's custom agents.
export const createChatAgent = (body: AgentFields & { name: string }) =>
  sendJson<ChatAgent>('/chat/agents', body)

export const updateChatAgent = (name: string, body: Partial<AgentFields>) =>
  request<ChatAgent>(`/chat/agents/${encodeURIComponent(name)}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })

export const deleteChatAgent = (name: string) =>
  request<null>(`/chat/agents/${encodeURIComponent(name)}`, { method: 'DELETE' })

// One turn: each event as it arrives. Refusals before the stream (an empty question, someone
// else's session) throw ApiError like any request.
export async function sendChatMessage(
  id: number,
  text: string,
  onEvent: (e: ChatEvent) => void,
): Promise<void> {
  const res = await fetch(
    `/api/chat/sessions/${id}/messages`,
    withHeaders(
      {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ text }),
      },
      workspace,
    ),
  )
  if (!res.ok || !res.body) {
    const body: unknown = await res.json().catch(() => null)
    throw failed(res, body)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    buffer += decoder.decode(value, { stream: !done })
    let end
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, end)
      if (!block.startsWith(':')) onEvent(parseEvent(block)) // a comment keeps a quiet stream open
      buffer = buffer.slice(end + 2)
    }
    if (done) return
  }
}

function parseEvent(block: string): ChatEvent {
  let event = ''
  let data = ''
  for (const line of block.split('\n')) {
    if (line.startsWith('event: ')) event = line.slice(7)
    else if (line.startsWith('data: ')) data += line.slice(6)
  }
  return { event, data: JSON.parse(data) } as ChatEvent
}
