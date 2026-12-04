// Typed helpers for every backend route. Components never call fetch() directly.

export type RunStatus = 'running' | 'paused' | 'done' | 'failed'

export interface Run {
  id: number
  project_id: number
  status: RunStatus
  started_at: string
  finished_at: string | null
}

export interface Project {
  id: number
  name: string
  source: string | null
  spec: string | null
  created_at: string
  latest_run?: Run | null
}

export interface Requirement {
  id: number
  req_code: string
  description: string
  is_ambiguous: boolean
  notes: string | null
}

export interface ProjectDetail extends Project {
  runs: Run[]
  requirements: Requirement[]
}

export interface TestCase {
  id: number
  requirement_id: number
  req_code: string
  requirement: string
  name: string
  description: string | null
  code: string
  status: 'pending' | 'approved' | 'rejected'
}

export interface ProgressEvent {
  kind: 'log' | 'status'
  step: string | null
  message: string
  time?: number
}

export interface MatrixTest {
  test_case_id: number
  name: string
  description: string | null
  code: string
  outcome: 'passed' | 'failed' | 'error' | 'skipped' | 'not_run'
  error_message: string | null
  verdict: 'real_bug' | 'broken_test' | 'env_issue' | null
  explanation: string | null
  bug_report: string | null
}

export interface MatrixRow {
  requirement_id: number
  req_code: string
  description: string
  is_ambiguous: boolean
  notes: string | null
  status: 'passing' | 'failing' | 'untested' | 'ambiguous'
  tests: MatrixTest[]
}

export interface Results {
  run: Run
  summary: {
    counts: Record<MatrixRow['status'], number>
    gaps: string[]
    real_bugs: number
    total: number
  }
  matrix: MatrixRow[]
}

/** Send a request and return the parsed JSON; throws an Error with the server's message on failure. */
async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, options)
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new Error(body?.detail ?? `${res.status} ${res.statusText}`)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

/** Send a JSON body with the given method. */
function sendJson<T>(path: string, method: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export const api = {
  /** All projects, newest first. */
  listProjects: () => request<Project[]>('/projects'),

  /** One project with its runs and requirements. */
  getProject: (id: number) => request<ProjectDetail>(`/projects/${id}`),

  /** Create a project; `form` holds name, spec/spec_file and github_url/code_zip. */
  createProject: (form: FormData) =>
    request<Project>('/projects', { method: 'POST', body: form }),

  /** Delete a project and everything under it. */
  deleteProject: (id: number) => request<void>(`/projects/${id}`, { method: 'DELETE' }),

  /** Start a new pipeline run for a project. */
  startRun: (projectId: number) =>
    request<{ run_id: number }>(`/projects/${projectId}/runs`, { method: 'POST' }),

  /** A run's status. */
  getRun: (id: number) => request<Run>(`/runs/${id}`),

  /** Continue a run that is paused for review. */
  resumeRun: (id: number) => request<Run>(`/runs/${id}/resume`, { method: 'POST' }),

  /** The tests generated in a run, for review. */
  listTests: (runId: number) => request<TestCase[]>(`/runs/${runId}/tests`),

  /** Approve, reject or edit one test. */
  updateTest: (id: number, changes: { code?: string; status?: TestCase['status'] }) =>
    sendJson<TestCase>(`/tests/${id}`, 'PATCH', changes),

  /** Traceability matrix and summary for a run. */
  getResults: (runId: number) => request<Results>(`/runs/${runId}/results`),

  /** Download links for the reports. */
  reportUrl: (runId: number, format: 'md' | 'csv') => `/api/runs/${runId}/report.${format}`,

  /** URL of the live progress stream (Server-Sent Events). */
  eventsUrl: (runId: number) => `/api/runs/${runId}/events`,
}
