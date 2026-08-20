// API 客户端：类型 + 请求封装（base 由 vite define 注入）
// 后端地址；API 全部挂在 /api 前缀下，截图等静态资源挂在根路径
const BACKEND_BASE: string = (globalThis as any).__API_BASE__ ?? 'http://localhost:8010'
export const API_BASE: string = `${BACKEND_BASE}/api`

export interface TestCase {
  id: number
  project_id: number
  name: string
  start_url: string
  goal: string
  max_steps: number
  timeout: number
  revision: number
}

export interface GlobalStats {
  projects: number
  test_cases: number
  batches: number
  runs: number
  running_batches: number
  running_runs: number
  case_status: Record<string, number>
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

export interface Project {
  id: number
  name: string
  description: string
  base_url: string
}

export interface ProjectOverview extends Project {
  test_cases: {
    id: number
    name: string
    start_url: string
    goal: string
    timeout: number
    max_steps: number
    latest_status: string | null
  }[]
  runs_total: number
  runs_passed: number
  runs_failed: number
  runs_review: number
}

export interface AssertionInput {
  kind: 'url_contains' | 'text_visible' | 'element_visible'
  target: string
}

export interface PlanStep {
  step: string
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
  evidence: string | null
}

export interface EvidenceRef {
  observation_id: number
  source_type: 'element' | 'url' | 'title'
  source_id: number | null
  claim: string
  resolved?: string | null
}

export interface AgentResult {
  verdict: 'PASS' | 'FAIL' | 'REVIEW' | null
  evidence: string[]
  evidence_refs: EvidenceRef[]
  visual_verdict?: { verdict: string; reason: string; evidence: string[] } | null
  plan_progress: PlanStep[]
  replans: { reason: string; added_steps: string[] }[]
}

export interface AssertionResults {
  deterministic: { kind: string; target: string; ok: boolean }[]
  agent: AgentResult
}

export interface RunStep {
  seq: number
  action: string
  element_id: number | null
  text: string | null
  url: string
  status: string
  reason: string
  screenshot_path: string
  semantic: {
    state_summary: string
    plan_progress: PlanStep[]
    verdict: string | null
  }
}

export interface Run {
  id: number
  test_case_id: number
  batch_id?: number
  status: 'running' | 'passed' | 'failed' | 'error' | 'review'
  started_at: string
  finished_at: string | null
  duration: number | null
  metrics: { actions?: number; llm_calls?: number; retries?: number }
  fail_reason: string
  screenshots: string[]
  assertions: AssertionResults
  steps: RunStep[]
  recovery: { seq: number; reason: string; recovered_action: string | null }[]
  test_case_name?: string
  project_name?: string
  goal?: string
  tc_snapshot?: {
    revision: number
    name: string
    start_url: string
    goal: string
    assertions: AssertionInput[]
    max_steps: number
    timeout: number
  } | null
}

export interface TestCaseDetail extends TestCase {
  assertions: AssertionInput[]
}

export interface Batch {
  id: number
  project_id: number
  name: string
  description: string
  test_case_ids: number[]
  concurrency: number
  status: 'running' | 'passed' | 'partial' | 'cancelled'
  created_at: string
  finished_at: string | null
  project_name?: string
}

export interface BatchRun {
  id: number
  test_case_id: number
  status: string
  started_at: string | null
  finished_at: string | null
  duration: number | null
  fail_reason: string
  test_case_name: string
}

export interface BatchDetail extends Batch {
  runs: BatchRun[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(API_BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`)
  return resp.json() as Promise<T>
}

export const api = {
  listProjects: () => request<Project[]>('/projects'),
  createProject: (name: string, baseUrl: string, description: string) =>
    request<Project>('/projects', { method: 'POST', body: JSON.stringify({ name, base_url: baseUrl, description }) }),
  getProjectOverview: (id: number) => request<ProjectOverview>(`/projects/${id}`),
  listTestCases: () => request<TestCase[]>('/test-cases'),
  getTestCase: (id: number) => request<TestCaseDetail>(`/test-cases/${id}`),
  updateTestCase: (id: number, body: {
    name: string
    start_url: string
    goal: string
    assertions: AssertionInput[]
    max_steps?: number
    timeout?: number
  }) => request<TestCase>(`/test-cases/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  listRevisions: (id: number) => request<TestCaseRevision[]>(`/test-cases/${id}/revisions`),
  createTestCase: (body: {
    project_id: number
    name: string
    start_url: string
    goal: string
    assertions: AssertionInput[]
    max_steps?: number
    timeout?: number
  }) => request<TestCase>('/test-cases', { method: 'POST', body: JSON.stringify(body) }),
  listRuns: (testCaseId?: number) =>
    request<Run[]>(`/runs${testCaseId != null ? `?test_case_id=${testCaseId}` : ''}`),
  getRun: (id: number) => request<Run>(`/runs/${id}`),
  startRun: (testCaseId: number) =>
    request<{ id: number; status: string }>('/runs', {
      method: 'POST',
      body: JSON.stringify({ test_case_id: testCaseId }),
    }),
  listBatches: (projectId?: number) =>
    request<Batch[]>(`/batches${projectId != null ? `?project_id=${projectId}` : ''}`),
  getStats: () => request<GlobalStats>('/stats'),
  getBatch: (id: number) => request<BatchDetail>(`/batches/${id}`),
  createBatch: (body: {
    project_id: number
    name: string
    description: string
    test_case_ids: number[]
    concurrency: number
    run_configs?: Record<string, { timeout?: number; max_steps?: number }>
  }) => request<Batch>('/batches', { method: 'POST', body: JSON.stringify(body) }),
  cancelBatch: (id: number) =>
    request<{ id: number; status: string }>(`/batches/${id}/cancel`, { method: 'POST' }),
}

export function screenshotUrl(path: string): string {
  return `${BACKEND_BASE}/${path}`
}
