declare const __API_BASE__: string | undefined

// 默认同源（构建产物部署到任意地址都正确）；本地开发由 vite proxy 转发
const BACKEND_BASE = typeof __API_BASE__ === 'string' && __API_BASE__ ? __API_BASE__ : ''
export const API_BASE = `${BACKEND_BASE}/api`

export type RunStatus = 'queued' | 'running' | 'passed' | 'failed' | 'error' | 'review' | 'cancelled'
export type TaskStatus = RunStatus | 'partial'
export type RunPhase = 'queued' | 'opening' | 'observing' | 'deciding' | 'acting' | 'recovering' | 'verifying' | 'completed'

export interface AssertionInput {
  kind: 'url_contains' | 'text_visible' | 'element_visible'
  target: string
}

export interface ProjectSummary {
  id: number
  name: string
  description: string
  base_url: string
  created_at: string
  archived_at: string | null
  test_count: number
  passed_count: number
  failed_count: number
  review_count: number
  error_count: number
  untested_count: number
  running_count: number
  latest_run_at: string | null
}

export interface ProjectTestCase {
  id: number
  name: string
  start_url: string
  goal: string
  timeout: number
  max_steps: number
  revision: number
  archived_at: string | null
  assertions: AssertionInput[]
  latest_status: RunStatus | null
  latest_run_id: number | null
  latest_run_started_at: string | null
  latest_run_at: string | null
}

export interface ProjectOverview {
  id: number
  name: string
  description: string
  base_url: string
  created_at: string
  archived_at: string | null
  test_cases: ProjectTestCase[]
  runs_total: number
  runs_passed: number
  runs_failed: number
  runs_review: number
  runs_error: number
  latest_run_at: string | null
}

export interface TestCaseDetail {
  id: number
  project_id: number
  project_name: string
  project_archived_at: string | null
  name: string
  start_url: string
  goal: string
  assertions: AssertionInput[]
  max_steps: number
  timeout: number
  revision: number
  archived_at: string | null
  base_url: string
  created_at: string
}

export interface TestCaseRevision {
  id: number
  revision: number
  name: string
  start_url: string
  goal: string
  assertions: AssertionInput[]
  max_steps: number
  timeout: number
  created_at: string
}

export interface TaskResultCounts {
  queued: number
  running: number
  passed: number
  failed: number
  review: number
  error: number
  cancelled: number
}

export interface RunTask {
  ref: string
  id: number
  display_id: string
  kind: 'single' | 'batch'
  name: string
  description: string
  project_id: number
  project_name: string
  project_archived_at?: string | null
  test_count: number
  done_count: number
  status: TaskStatus
  created_at: string
  finished_at: string | null
  duration: number | null
  concurrency?: number
  result_counts: TaskResultCounts
}

export interface RunTaskPage {
  items: RunTask[]
  page: number
  page_size: number
  total: number
  pages: number
  summary: {
    total: number
    running: number
    attention: number
    today: number
  }
}

export interface RunTaskChild {
  id: number
  test_case_id: number
  test_case_name: string
  goal: string
  assertions: AssertionInput[]
  status: RunStatus
  phase: RunPhase
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration: number | null
  fail_reason: string
  tc_snapshot: RunSnapshot | null
}

export interface RunTaskDetail extends RunTask {
  runs: RunTaskChild[]
  run_configs?: Record<string, { timeout: number; max_steps: number }>
}

export interface RunTaskDetailPage extends RunTaskDetail {
  runs_page: number
  runs_page_size: number
  runs_total: number
  runs_pages: number
}

export interface PlanStep {
  step: string
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
  evidence: string | null
}

export interface EvidenceRef {
  observation_id: number
  source_type: 'element' | 'url' | 'title' | 'body'
  source_id: number | null
  claim: string
  quote?: string
  resolved?: string | null
}

export interface AgentResult {
  verdict: 'PASS' | 'FAIL' | 'REVIEW' | null
  completion_claim?: 'achieved' | 'blocked' | 'uncertain' | null
  evidence: string[]
  evidence_refs: EvidenceRef[]
  visual_verdict?: { verdict: string; reason: string; evidence: string[] } | null
  plan_progress: PlanStep[]
  replans: { reason: string; added_steps: string[] }[]
}

export interface RunStep {
  seq: number
  action: string
  element_id: number | null
  observation_id?: number | null
  action_data?: { x?: number; y?: number; path?: { x: number; y: number }[] }
  text: string | null
  url: string
  status: string
  reason: string
  screenshot_path: string
  semantic: {
    state_summary?: string
    plan_progress?: PlanStep[]
    verdict?: string | null
    completion_claim?: 'achieved' | 'blocked' | 'uncertain' | null
  }
}

export interface RunSnapshot {
  project_id?: number
  project_name?: string
  base_url?: string
  revision: number
  name: string
  start_url: string
  goal: string
  assertions: AssertionInput[]
  max_steps: number
  timeout: number
}

export interface Run {
  id: number
  test_case_id: number
  batch_id?: number | null
  task_ref: string
  project_id?: number
  project_name?: string
  test_case_name?: string
  goal?: string
  status: RunStatus
  phase: RunPhase
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration: number | null
  metrics: {
    actions?: number; llm_calls?: number; dom_calls?: number; visual_calls?: number
    input_tokens?: number; output_tokens?: number; model_latency_ms?: number
    decision_mode?: string; decision_model_failures?: number; retries?: number
  }
  fail_reason: string
  failure_code?: string
  judgment?: {
    status?: RunStatus
    failure_code?: string | null
    reason?: string
    semantic?: { verdict: 'PASS' | 'FAIL'; confidence: number; reason: string; fact_ids: string[] } | null
    visual?: { verdict: 'PASS' | 'FAIL'; confidence: number; reason: string; evidence: string[] } | null
    facts?: { fact_id: string; source_type: string; value: string; claim: string; state?: Record<string, unknown> }[]
    invalid_evidence?: string[]
    decision_model_error?: string
    review_reason?: {
      code?: 'INCOMPLETE_STEPS' | 'ACTION_JUDGMENT_CONFLICT' | string
      summary: string
      machine_verdict?: 'PASS' | 'FAIL' | null
      machine_reason?: string
      confidence?: number | null
      details?: string[]
    } | null
  }
  oracle?: { available?: boolean; done?: boolean | null; reward?: number | null }
  screenshots: string[]
  assertions: {
    deterministic: { kind: string; target: string; ok: boolean }[]
    agent: Partial<AgentResult>
  }
  steps: RunStep[]
  recovery: { seq: number; reason: string; recovered_action: string | null }[]
  tc_snapshot: RunSnapshot | null
  manual_review: {
    original_status: 'review'
    verdict: 'passed' | 'failed'
    note: string
    reviewed_at: string
  } | null
}

export interface RunListItem {
  id: number
  test_case_id: number
  batch_id: number | null
  status: RunStatus
  phase: RunPhase
  created_at: string
  started_at: string | null
  finished_at: string | null
  duration: number | null
  fail_reason: string
  metrics: Record<string, number | string>
  test_case_name: string
  project_name: string
  project_id: number
  goal: string
}

export interface RunListPage {
  items: RunListItem[]
  page: number
  page_size: number
  total: number
  pages: number
  latest: RunListItem | null
}

export interface DashboardData {
  period: '24h' | '7d' | '30d'
  task_count: number
  completed_test_count: number
  results: { passed: number; failed: number; review: number; error: number; pass_rate: number | null }
  active_tasks: RunTask[]
  attention: RunListItem[]
  recent_tasks: RunTask[]
}

export interface SystemCapacity {
  available_mb: number | null
  per_run_mb: number
  reserve_mb: number
  max_concurrency: number
}

export interface ModelSetting {
  kind: 'agent' | 'vision'
  enabled: boolean
  model_name: string
  base_url: string
  protocol: 'openai' | 'anthropic'
  api_key_configured: boolean
  api_key_hint: string
  connection_status: string
  last_error: string
  last_tested_at: string | null
  source: 'database' | 'environment'
}

export class ApiError extends Error {
  status: number
  code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(API_BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  const text = await response.text()
  const payload = text ? JSON.parse(text) : null
  if (!response.ok) {
    const detail = payload?.detail ?? payload
    throw new ApiError(response.status, detail?.code ?? 'REQUEST_FAILED', detail?.message ?? String(detail ?? response.status))
  }
  return payload as T
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  listProjects: (scope: 'active' | 'archived' | 'all' = 'active') =>
    request<ProjectSummary[]>(`/projects?scope=${scope}`),
  getProject: (id: number, testScope: 'active' | 'archived' = 'active') =>
    request<ProjectOverview>(`/projects/${id}?test_scope=${testScope}`),
  createProject: (body: { name: string; base_url: string; description: string }) =>
    request<ProjectSummary>('/projects', json('POST', body)),
  updateProject: (id: number, body: { name: string; base_url: string; description: string }) =>
    request<ProjectSummary>(`/projects/${id}`, json('PUT', body)),
  archiveProject: (id: number) => request<ProjectSummary>(`/projects/${id}/archive`, json('POST')),
  restoreProject: (id: number) => request<ProjectSummary>(`/projects/${id}/restore`, json('POST')),

  getTestCase: (id: number) => request<TestCaseDetail>(`/test-cases/${id}`),
  createTestCase: (body: {
    project_id: number; name: string; start_url: string; goal: string
    assertions: AssertionInput[]; max_steps: number; timeout: number
  }) => request<TestCaseDetail>('/test-cases', json('POST', body)),
  updateTestCase: (id: number, body: {
    name: string; start_url: string; goal: string
    assertions: AssertionInput[]; max_steps: number; timeout: number
  }) => request<TestCaseDetail>(`/test-cases/${id}`, json('PUT', body)),
  copyTestCase: (id: number) => request<TestCaseDetail>(`/test-cases/${id}/copy`, json('POST')),
  archiveTestCase: (id: number) => request<TestCaseDetail>(`/test-cases/${id}/archive`, json('POST')),
  restoreTestCase: (id: number) => request<TestCaseDetail>(`/test-cases/${id}/restore`, json('POST')),
  listRevisions: (id: number) => request<TestCaseRevision[]>(`/test-cases/${id}/revisions`),

  listRunTasks: (params: { projectId?: number; status?: string; q?: string; kind?: 'single' | 'batch' } = {}) => {
    const search = new URLSearchParams()
    if (params.projectId != null) search.set('project_id', String(params.projectId))
    if (params.status) search.set('status', params.status)
    if (params.q) search.set('q', params.q)
    if (params.kind) search.set('kind', params.kind)
    return request<RunTask[]>(`/run-tasks${search.size ? `?${search}` : ''}`)
  },
  listRunTasksPage: (params: { page: number; pageSize: number; projectId?: number; status?: string; q?: string; kind?: 'single' | 'batch' }) => {
    const search = new URLSearchParams({ page: String(params.page), page_size: String(params.pageSize) })
    if (params.projectId != null) search.set('project_id', String(params.projectId))
    if (params.status) search.set('status', params.status)
    if (params.q) search.set('q', params.q)
    if (params.kind) search.set('kind', params.kind)
    return request<RunTaskPage>(`/run-tasks?${search}`)
  },
  createRunTask: (body: {
    project_id: number; name: string; description: string; concurrency: number
    test_cases: { test_case_id: number; max_steps?: number; timeout?: number }[]
  }) => request<{ ref: string; id: number; kind: string; primary_run_id: number | null }>('/run-tasks', json('POST', body)),
  getRunTask: (ref: string) => request<RunTaskDetail>(`/run-tasks/${ref}`),
  getRunTaskPage: (ref: string, params: { page: number; pageSize: number; status?: string }) => {
    const search = new URLSearchParams({ page: String(params.page), page_size: String(params.pageSize) })
    if (params.status && params.status !== 'all') search.set('status', params.status)
    return request<RunTaskDetailPage>(`/run-tasks/${ref}?${search}`)
  },
  cancelRunTask: (ref: string) => request<{ ref: string; status: string }>(`/run-tasks/${ref}/cancel`, json('POST')),

  listRuns: (testCaseId?: number) =>
    request<RunListItem[]>(`/runs${testCaseId != null ? `?test_case_id=${testCaseId}` : ''}`),
  listRunsPage: (params: { page: number; pageSize: number; testCaseId?: number }) => {
    const search = new URLSearchParams({ page: String(params.page), page_size: String(params.pageSize) })
    if (params.testCaseId != null) search.set('test_case_id', String(params.testCaseId))
    return request<RunListPage>(`/runs?${search}`)
  },
  getRun: (id: number) => request<Run>(`/runs/${id}`),
  reviewRun: (id: number, verdict: 'passed' | 'failed', note: string) =>
    request<Run>(`/runs/${id}/review`, json('POST', { verdict, note })),

  getDashboard: (period: '24h' | '7d' | '30d', signal?: AbortSignal) => request<DashboardData>(`/dashboard?period=${period}`, { signal }),
  getSystemCapacity: () => request<SystemCapacity>('/system/capacity'),
  getModelSettings: () => request<{ agent: ModelSetting; vision: ModelSetting }>('/settings/models'),
  testModelSetting: (kind: 'agent' | 'vision', body: {
    enabled: boolean; model_name: string; base_url: string; api_key: string; protocol?: 'openai' | 'anthropic'
  }) => request<{ ok: boolean; message: string }>(`/settings/models/${kind}/test`, json('POST', body)),
  saveModelSetting: (kind: 'agent' | 'vision', body: {
    enabled: boolean; model_name: string; base_url: string; api_key: string; protocol?: 'openai' | 'anthropic'
  }) => request<ModelSetting>(`/settings/models/${kind}`, json('PUT', body)),
}

export function screenshotUrl(path: string): string {
  return `${BACKEND_BASE}/${path.replace(/^\//, '')}`
}
